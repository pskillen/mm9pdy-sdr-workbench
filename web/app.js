import htm from "htm";
import { h, render } from "preact";
import { useEffect, useState } from "preact/hooks";
import { Bench, Panel, Shell } from "./views/shell.js";
import { connect, phoneWidth } from "./ws.js";

const html = htm.bind(h);
const desktopTabs = [
  ["bench", "Bench"],
  ["project", "Project"],
  ["runs", "Runs"],
  ["compare", "Compare"],
];
const phoneTabs = [
  ["bench", "Steps"],
  ["live", "Live"],
  ["results", "Results"],
  ["project", "Project"],
  ["runs", "Runs"],
];

const views = new Map([
  ["bench", Bench],
  ["live", Bench],
  ["results", Bench],
  ["project", () => html`<${Panel} title="Project" />`],
  ["runs", () => html`<${Panel} title="Runs" />`],
  ["compare", () => html`<${Panel} title="Compare" />`],
]);

function App() {
  const [hash, setHash] = useState(location.hash);
  const [phone, setPhone] = useState(phoneWidth.matches);

  useEffect(() => {
    const onHash = () => setHash(location.hash);
    const onWidth = (event) => setPhone(event.matches);
    addEventListener("hashchange", onHash);
    phoneWidth.addEventListener("change", onWidth);
    return () => {
      removeEventListener("hashchange", onHash);
      phoneWidth.removeEventListener("change", onWidth);
    };
  }, []);

  const page = hash.slice(2);
  const route = hash.startsWith("#/") && views.has(page) ? page : "bench";
  const tabs = phone ? phoneTabs : desktopTabs;
  const active = !phone && (route === "live" || route === "results") ? "bench" : route;
  const View = views.get(route);
  return html`<${Shell} tabs=${tabs} active=${active} phone=${phone}>
    <${View} route=${route} phone=${phone} />
  <//>`;
}

render(html`<${App} />`, document.querySelector("#workbench"));
connect();
