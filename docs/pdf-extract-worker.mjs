import { getDocument, VerbosityLevel } from './vendor/pdfjs-6.5.438/pdf.min.mjs';
// PDF.js discovers this handler and uses its loopback transport inside this
// dedicated worker, never on the page thread or in a nested worker.
import './vendor/pdfjs-6.5.438/pdf.worker.min.mjs';

const MAX_TEXT_BYTES = 512 * 1024;

class NoExternalAssets {
  async fetch() {
    throw new Error('External PDF assets are disabled.');
  }
}

const PAGINATION_WORD_RE = /^(?:[-–—|•·]\s*)?(?:page|p[aá]gina|p[aá]g\.?)\s*\d{1,3}(?:\s*(?:of|de|\/)\s*\d{1,3})?(?:\s*[-–—|•·])?$/iu;
const PAGINATION_RATIO_RE = /^(?:[-–—|•·]\s*)?(\d{1,3})\s*(?:of|de)\s*(\d{1,3})(?:\s*[-–—|•·])?$/iu;
const PAGINATION_DASH_RE = /^[-–—]\s*\d{1,3}\s*[-–—]$/u;

function isPaginationLine(value) {
  const trimmed = value.trim();
  if (!trimmed || trimmed.length > 40) return false;
  if (PAGINATION_WORD_RE.test(trimmed) || PAGINATION_DASH_RE.test(trimmed)) return true;
  const ratio = trimmed.match(PAGINATION_RATIO_RE);
  if (!ratio) return false;
  const current = Number(ratio[1]);
  const total = Number(ratio[2]);
  return current >= 1 && total >= current && total <= 99;
}

async function readText(buffer, maxPages) {
  // Supply bytes only. No URLs, asset fetching, renderer, or script sandbox.
  const task = getDocument({
    data: new Uint8Array(buffer),
    verbosity: VerbosityLevel.ERRORS,
    useWorkerFetch: false,
    BinaryDataFactory: NoExternalAssets,
    useWasm: false,
    useSystemFonts: false,
    disableFontFace: true,
    disableWorkerRendering: true,
    isOffscreenCanvasSupported: false,
    isImageDecoderSupported: false,
    enableXfa: false,
  });
  const pdf = await task.promise;
  if (pdf.numPages > maxPages) throw new Error('pdf-too-many-pages');
  const output = new Uint8Array(MAX_TEXT_BYTES);
  const encoder = new TextEncoder();
  let length = 0;
  let lineBuffer = '';
  let lineBytes = 0;
  let pendingPageBreak = false;
  const text = () => new TextDecoder().decode(output.subarray(0, length)).trim();
  const append = (value) => {
    const { read, written } = encoder.encodeInto(value, output.subarray(length));
    length += written;
    if (read !== value.length) throw new Error('pdf-text-too-large');
  };
  const flushLine = (withNewline) => {
    if (lineBuffer && !isPaginationLine(lineBuffer)) {
      if (pendingPageBreak && length > 0) {
        append('\n');
        pendingPageBreak = false;
      }
      append(lineBuffer);
      if (withNewline) append('\n');
    } else if (!lineBuffer && withNewline && length > 0 && !pendingPageBreak) {
      append('\n');
    }
    lineBuffer = '';
    lineBytes = 0;
  };

  for (let i = 1; i <= pdf.numPages; i++) {
    if (i > 1 && length > 0) pendingPageBreak = true;
    const page = await pdf.getPage(i);
    const reader = page.streamTextContent().getReader();
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const item of value.items) {
        if (!('str' in item)) continue;
        lineBytes += encoder.encode(item.str).byteLength;
        if (length + lineBytes > MAX_TEXT_BYTES) throw new Error('pdf-text-too-large');
        lineBuffer += item.str;
        if (item.hasEOL) flushLine(true);
      }
    }
    flushLine(false);
    page.cleanup();
  }
  return text();
}

// The caller terminates this single-use worker on every outcome, including
// when parsing or stream cleanup is stuck. No work is deferred in the page.
self.onmessage = async ({ data }) => {
  if (!data || !(data.buffer instanceof ArrayBuffer)) return;
  try {
    self.postMessage({ type: 'pdf-text', text: await readText(data.buffer, data.maxPages) });
  } catch (error) {
    const code = error?.message;
    self.postMessage({ type: 'pdf-text', error: ['pdf-too-many-pages', 'pdf-text-too-large'].includes(code)
      ? code : 'pdf-extraction-failed' });
  }
};
