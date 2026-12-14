const isolationOrigin = "https://isolation.serpens.invalid";

export class Bridge {
  #native = window.chrome.webview;
  #session;
  #frame;
  #next = 0;
  #pending = new Map();
  #listeners = new Map();
  #ready = false;
  #waiting = new Set();
  #markReady;
  ready = new Promise((resolve) => { this.#markReady = resolve; });

  constructor() {
    this.#native.addEventListener("message", ({ data }) => {
      if (data?.type === "bootstrap" && !this.#session) {
        this.#start(data.session);
        return;
      }
      if (data?.session !== this.#session) return;
      if (data.type === "ready") {
        this.#ready = true;
        this.#markReady();
        for (const dispatch of this.#waiting) dispatch();
        this.#waiting.clear();
      }
      if (data.type === "event") {
        const handler = this.#listeners.get(data.subscription);
        Promise.resolve()
          .then(() => handler?.(data.payload))
          .catch((error) => console.error("Serpens event listener failed", error))
          .finally(() => this.#send({ type: "event_ack", id: data.event_id }));
      }
      const request = this.#pending.get(data.id);
      if (data.type === "result") request?.resolve(data.value);
      if (data.type === "error") request?.reject(new Error(data.error.code));
    });
    window.addEventListener("message", (event) => {
      const frame = document.querySelector("#serpens-isolation");
      if (event.origin !== isolationOrigin || !frame || event.source !== frame.contentWindow
          || event.data?.transport !== "serpens") return;
      const { initialized, session, denied, failed, envelope } = event.data;
      if (initialized && !this.#session) {
        this.#frame = event.source;
        this.#start(session);
      } else if (envelope?.session === this.#session && this.#frame === event.source) {
        this.#native.postMessage(envelope);
      } else if (session === this.#session && this.#frame === event.source) {
        if (denied) this.#pending.get(denied)?.reject(new Error("ISOLATION_DENIED"));
        if (failed) {
          for (const request of this.#pending.values()) request.reject(new Error("ISOLATION_FAILED"));
        }
      }
    });
  }

  #start(session) {
    this.#session = session;
    this.#send({ type: "hello" });
  }

  #send(data) {
    const request = { ...data, v: 1, session: this.#session };
    if (this.#frame) this.#frame.postMessage({ transport: "serpens", request }, isolationOrigin);
    else this.#native.postMessage(request);
  }

  #request(message, onResult, options = {}) {
    const { signal, timeoutMs = /* serpens:request_timeout_ms */ 5000 } = options;
    return new Promise((resolve, reject) => {
      let id;
      const settle = (callback, value) => {
        clearTimeout(timeout);
        signal?.removeEventListener("abort", abort);
        this.#waiting.delete(dispatch);
        this.#pending.delete(id);
        callback(value);
      };
      const abort = () => {
        if (id) this.#send({ type: "cancel", id });
        else settle(reject, new Error("CANCELLED"));
      };
      const dispatch = () => {
        id = String(++this.#next);
        this.#pending.set(id, {
          resolve: (value) => {
            onResult?.(value);
            settle(resolve, value);
          },
          reject: (error) => settle(reject, error),
        });
        try {
          this.#send({ ...message, id });
        } catch (error) {
          settle(reject, error);
        }
      };
      const timeout = setTimeout(() => {
        try {
          if (id && message.type === "invoke") abort();
        } finally {
          settle(reject, new Error("IPC_TIMEOUT"));
        }
      }, timeoutMs);
      if (signal?.aborted) {
        abort();
        return;
      }
      signal?.addEventListener("abort", abort, { once: true });
      if (this.#ready) dispatch();
      else this.#waiting.add(dispatch);
    });
  }

  invoke(command, args, options) {
    return this.#request({ type: "invoke", command, args }, undefined, options);
  }

  async listen(topic, filter, callback) {
    const { subscription } = await this.#request({ type: "subscribe", topic, filter },
      (value) => this.#listeners.set(value.subscription, callback));
    return () => this.#request({ type: "unsubscribe", subscription }, () => this.#listeners.delete(subscription));
  }
}
