import { Bridge } from "./bridge.js";

const bridge = new Bridge();
Object.defineProperty(window, "serpens", {
  value: Object.freeze({
    invoke: bridge.invoke.bind(bridge),
    listen: bridge.listen.bind(bridge),
  }),
});

const startup = document.querySelector("#serpens-startup");
if (startup) {
  const timeout = setTimeout(() => {
    const status = startup.querySelector("[role=status]");
    if (status) status.textContent = "The desktop connection is taking longer than expected.";
  }, 10000);
  bridge.ready.then(() => {
    clearTimeout(timeout);
    startup.hidden = true;
  });
}

const status = document.querySelector("#serpens-status");
if (status) {
  window.serpens.invoke("app.ping", { scope: "desktop", name: "Serpens" })
    .then(({ message }) => { status.textContent = message; })
    .catch((error) => { status.textContent = error.message; });
}
