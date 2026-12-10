# libsodium.js 0.8.4

These are unmodified classic browser bundles from the official `libsodium` and `libsodium-wrappers` npm distributions (standard, not sumo). Both packages identify [jedisct1/libsodium.js](https://github.com/jedisct1/libsodium.js) and `gitHead` `2830fcf2ce8cefd3fdc7e1efc9fc1cee1d2d95b7`, which matches the [upstream 0.8.4 tag](https://github.com/jedisct1/libsodium.js/releases/tag/0.8.4) that GitHub reports as signature-verified. Both packaged license files match the tagged upstream [ISC license](LICENSE) byte for byte.

## Artifact verification

- [`libsodium` tarball](https://registry.npmjs.org/libsodium/-/libsodium-0.8.4.tgz)
  - SHA-256: `ff817a39d4664e2aef5b15fcbe729e9a4060d931929b03af624cc8a5588625eb`
  - Registry SHA-512 SRI: `sha512-lMcYaRi0zcs7tarATsQUYC7rstliIXZuoq0c6zXSgNtSNtdvBgkSegjWhpMJAXzKX3SUSwIp7+zEsob+j3LuRw==`
- [`libsodium-wrappers` tarball](https://registry.npmjs.org/libsodium-wrappers/-/libsodium-wrappers-0.8.4.tgz)
  - SHA-256: `858ad2910255d9b6c3527d6b7e8bcfcd98917a495ad2c97775bf2bfede13dfaf`
  - Registry SHA-512 SRI: `sha512-mu8aAWucZjTB5O/BtGXtW4e1agy7uHxNYG7zPthmmD1jU43LCDmSWZLN4JhflbdPXj3yDO4lxM1O9hLDgIOXDw==`

Both tarballs matched their version-specific registry SRI values. Both npm registry signatures over `name@version:integrity` were verified against the [npm registry keys](https://registry.npmjs.org/-/npm/v1/keys), using key ID `SHA256:DhQ8wR5APBvFHLF/+Tc+AYvPOdTpcIDqOhxsBHRwC7U`. This is verification of registry signatures and upstream release metadata, not a reproducible build or an npm build provenance attestation.

| Packaged path | Local file | SHA-256 |
| --- | --- | --- |
| `package/dist/modules/libsodium.js` | `libsodium.js` | `9d9731995989ac2d7c73ba4fb6717e43cd2a4a4299c442b710c2d9e5065b14d1` |
| `package/dist/modules/libsodium-wrappers.js` | `libsodium-wrappers.js` | `d015a93315140974698318d94274ff63c6d22530d8b0e3f3770d9bfeadc7eb60` |
| `package/LICENSE` (both tarballs) | `LICENSE` | `ce7b8ba14db085aadb72359226ccf7273225db31dad653242a7726a10dabbbd4` |

## Browser sealed boxes

`seal-secret.mjs` accepts a string and a recipient X25519 public key (standard padded base64, 32 decoded bytes). It returns standard padded base64 of libsodium `crypto_box_seal` ciphertext. It does not transmit or persist the secret, key, or ciphertext. It rejects invalid inputs and fails closed if a secure random source or the library is unavailable. The recipient key must come from the intended, authenticated destination. Sealing protects the payload for that recipient, not from malicious scripts or extensions already running in the browser. The helper clears its temporary UTF-8 byte array; JavaScript strings and other runtime copies cannot be reliably erased.

The module and both classic scripts are same-origin assets and work with `default-src 'none'; script-src 'self'`. If a more specific `script-src-elem` is set, it must also permit these same-origin scripts. The official classic runtime tries its embedded WASM and uses the bundled ASM JavaScript implementation when WASM compilation is denied. No `unsafe-eval`, `wasm-unsafe-eval`, inline script, worker, `blob:` or `data:` source, `connect-src` allowance, npm installation, or CDN is needed at runtime. Serve the scripts with a JavaScript MIME type. The classic bundles reserve their upstream `window.libsodium` and `window.sodium` globals.

When updating, verify the registry artifacts and licenses, extract only the listed members, update the checksums, and rerun `RUN_BROWSER_SEALED_BOX=1 python -m unittest discover -s tests -p test_browser_sealed_box.py -v` with Chromium, Playwright and PyNaCl available.
