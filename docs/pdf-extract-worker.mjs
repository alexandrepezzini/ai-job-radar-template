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
  const text = () => new TextDecoder().decode(output.subarray(0, length)).trim();
  const append = (value) => {
    const { read, written } = encoder.encodeInto(value, output.subarray(length));
    length += written;
    if (read !== value.length) throw new Error('pdf-text-too-large');
  };

  for (let i = 1; i <= pdf.numPages; i++) {
    if (i > 1) append('\n');
    const page = await pdf.getPage(i);
    const reader = page.streamTextContent().getReader();
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const item of value.items) {
        if (!('str' in item)) continue;
        append(item.str);
        if (item.hasEOL) append('\n');
      }
    }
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
