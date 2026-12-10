const vendor = new URL("./vendor/libsodium-0.8.4/", import.meta.url);
const publicKeyPattern = /^[A-Za-z0-9+/]{43}=$/;
let sodiumReady;

function loadScript(filename) {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = new URL(filename, vendor).href;
    script.onload = () => { script.remove(); resolve(); };
    script.onerror = () => { script.remove(); reject(new Error("sealed-box-unavailable")); };
    document.head.append(script);
  });
}

async function initializeSodium() {
  await loadScript("libsodium.js");
  const runtime = globalThis.libsodium;
  // The upstream ASM fallback replaces the runtime's fields, including `ready`.
  // Wait for either backend, then provide the resolved promise the wrapper expects.
  if (!runtime) throw new Error("sealed-box-unavailable");
  await runtime.ready;
  if (typeof runtime._sodium_init !== "function") throw new Error("sealed-box-unavailable");
  runtime.ready ??= Promise.resolve();
  await loadScript("libsodium-wrappers.js");
  const sodium = globalThis.sodium;
  if (sodium?.libsodium !== runtime) throw new Error("sealed-box-unavailable");
  await sodium.ready;
  return sodium;
}

/** Seal a UTF-8 string to a recipient's standard padded base64 X25519 public key. */
export async function sealSecret(value, publicKey) {
  if (typeof value !== "string") throw new TypeError("invalid-secret-value");
  if (typeof publicKey !== "string" || publicKey.length !== 44 || !publicKeyPattern.test(publicKey)) {
    throw new TypeError("invalid-public-key");
  }
  const decoded = atob(publicKey);
  if (btoa(decoded) !== publicKey) throw new TypeError("invalid-public-key");
  const key = Uint8Array.from(decoded, character => character.charCodeAt(0));

  try {
    sodiumReady ??= initializeSodium();
    const sodium = await sodiumReady;
    const plaintext = new TextEncoder().encode(value);
    try {
      const ciphertext = sodium.crypto_box_seal(plaintext, key);
      return sodium.to_base64(ciphertext, sodium.base64_variants.ORIGINAL);
    } finally {
      plaintext.fill(0);
    }
  } catch {
    throw new Error("sealed-box-failed");
  }
}
