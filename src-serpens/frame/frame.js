"use strict";

const appOrigin = "https://app.serpens.invalid";
const encoder = new TextEncoder();

window.initializeIsolation = async (encodedKey, session, windowId) => {
  delete window.initializeIsolation;
  const bytes = Uint8Array.from(atob(encodedKey), (character) => character.charCodeAt(0));
  const key = await crypto.subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt"]);
  bytes.fill(0);
  let sequence = 0;
  let queue = Promise.resolve();
  window.addEventListener("message", (event) => {
    if (event.origin !== appOrigin || event.source !== window.parent) return;
    const request = event.data?.request;
    if (event.data?.transport !== "serpens" || request?.session !== session || request.v !== 1) return;
    queue = queue.then(async () => {
      try {
        if (!["hello", "invoke", "subscribe", "unsubscribe", "cancel", "event_ack", "receive"].includes(request.type)) return;
        if (sequence >= 0xffffffff) return;
        sequence += 1;
        const nonce = new Uint8Array(12);
        new DataView(nonce.buffer).setUint32(8, sequence);
        const aad = encoder.encode(JSON.stringify([1, windowId, session, "up", sequence]));
        const ciphertext = new Uint8Array(await crypto.subtle.encrypt(
          { name: "AES-GCM", iv: nonce, additionalData: aad }, key,
          encoder.encode(JSON.stringify(request)),
        ));
        let binary = "";
        for (const byte of ciphertext) binary += String.fromCharCode(byte);
        window.parent.postMessage({
          transport: request.type === "receive" ? "serpens-receive" : "serpens",
          envelope: { type: "sealed", seq: sequence, session, ciphertext: btoa(binary) },
        }, appOrigin);
      } catch {
        window.parent.postMessage({ transport: "serpens", failed: true, session }, appOrigin);
      }
    });
  });
  window.parent.postMessage({ transport: "serpens", initialized: true, session }, appOrigin);
};
