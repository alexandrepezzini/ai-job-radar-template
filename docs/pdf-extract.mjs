const MAX_INPUT_BYTES = 5 * 1024 * 1024;
const MAX_PAGES = 40;
const TIMEOUT_MS = 10_000;
const PDF_SIGNATURE = [0x25, 0x50, 0x44, 0x46, 0x2d]; // %PDF-

/**
 * Read up to maxPages pages locally (use 15 for résumés and 40 for profiles).
 * Takes ownership of buffer once parsing starts. Returns at most 512 KiB of
 * UTF-8 text, or an empty string if no text is extractable. Errors have stable
 * codes as their messages; no parser diagnostics or document data are exposed.
 */
export async function extractPdf(buffer, maxPages) {
  if (!(buffer instanceof ArrayBuffer) || buffer.byteLength < PDF_SIGNATURE.length) {
    throw new Error('invalid-pdf');
  }
  if (buffer.byteLength > MAX_INPUT_BYTES) throw new Error('pdf-too-large');
  const prefix = new Uint8Array(buffer, 0, PDF_SIGNATURE.length);
  if (!PDF_SIGNATURE.every((byte, i) => prefix[i] === byte)) throw new Error('invalid-pdf');
  if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > MAX_PAGES) {
    throw new Error('invalid-page-limit');
  }

  return new Promise((resolve, reject) => {
    let worker;
    function finish(text, errorCode) {
      clearTimeout(timer);
      worker?.terminate();
      if (errorCode) reject(new Error(errorCode));
      else resolve(text);
    }

    const timer = setTimeout(() => finish(null, 'pdf-timeout'), TIMEOUT_MS);
    try {
      worker = new Worker(new URL('./pdf-extract-worker.mjs', import.meta.url), { type: 'module' });
      worker.onmessage = ({ data }) => {
        if (data?.type !== 'pdf-text') return;
        if (typeof data.text === 'string') finish(data.text);
        else finish(null, ['pdf-too-many-pages', 'pdf-text-too-large'].includes(data.error)
          ? data.error : 'pdf-extraction-failed');
      };
      worker.onerror = (event) => {
        event.preventDefault();
        finish(null, 'pdf-extraction-failed');
      };
      worker.onmessageerror = () => finish(null, 'pdf-extraction-failed');
      worker.postMessage({ buffer, maxPages }, [buffer]);
    } catch {
      finish(null, 'pdf-extraction-failed');
    }
  });
}
