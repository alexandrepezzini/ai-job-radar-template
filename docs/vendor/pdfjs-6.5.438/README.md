# PDF.js 6.5.438

These files are unmodified members of Mozilla's `pdfjs-dist` 6.5.438 npm distribution. See [LICENSE](LICENSE) (Apache-2.0) and the [upstream source](https://github.com/mozilla/pdf.js/tree/v6.5.438).

Registry artifact: <https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-6.5.438.tgz>

- SHA-256: `7461aefcd27c4ef0dd76f9ca5760f09466eb6b3f934432670c12132e7b3d6faa`
- SHA-512 SRI: `sha512-vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA==`

| Packaged path | Local file | SHA-256 |
| --- | --- | --- |
| `package/build/pdf.min.mjs` | `pdf.min.mjs` | `3a88402882cfa3e7e72c2c9b5149f52f0f88baf1c5b62aa11a41abdbc2072440` |
| `package/build/pdf.worker.min.mjs` | `pdf.worker.min.mjs` | `1e64c8240e54735ec5913b37acd5134747799cb8c6bb3777c70adbc01232d2aa` |
| `package/LICENSE` | `LICENSE` | `0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594` |

## Local text extraction

Only the two generic browser modules are served; there are no runtime dependencies on npm, CDNs, source maps, fonts, CMaps, or WASM assets. Extraction reads transferred PDF bytes only, in a dedicated worker. It does not render, execute PDF scripts, follow document links, or perform OCR. The worker is terminated on success, failure, or deadline, and extraction itself does not store or upload the PDF or text. Image-only PDFs can return empty text; fonts that require optional external mapping data can limit the result.

When updating, verify the registry artifact against its integrity value, extract only the listed members, update their checksums, and rerun `RUN_BROWSER_PDF=1 python -m unittest discover -s tests -p test_browser_pdf.py -v` with the project's Chromium/Playwright setup.
