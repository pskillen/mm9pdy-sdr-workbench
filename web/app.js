import htm from "htm";
import { h, render } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { clearBench } from "./bench.js";
import { benchRun, libraryNotice, selectedKeyup, serverState, shownResults, switchNotice } from "./state.js";
import { CatalogView } from "./views/catalog.js";
import { Compare } from "./views/compare.js";
import { Projects } from "./views/projects.js";
import { ProjectView } from "./views/project.js";
import { Runs } from "./views/runs.js";
import { wasSwitchedHere } from "./views/project-chip.js";
import { Bench, Shell } from "./views/shell.js";
import { Waterfall } from "./views/waterfall-page.js";
import { connect, phoneWidth } from "./ws.js";

const html = htm.bind(h);
const desktopTabs = [
  ["bench", "Bench"],
  ["project", "Project"],
  ["runs", "Runs"],
  ["compare", "Compare"],
  ["catalog", "Catalog"],
];
const phoneTabs = [
  ["bench", "Steps"],
  ["live", "Live"],
  ["results", "Results"],
  ["project", "Project"],
  ["runs", "Runs"],
  ["catalog", "Catalog"],
];

const views = new Map([
  ["bench", Bench],
  ["live", Bench],
  ["results", Bench],
  ["project", ProjectView],
  ["projects", Projects],
  ["runs", Runs],
  ["compare", Compare],
  ["waterfall", Waterfall],
  ["catalog", CatalogView],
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

  // Results of a run that was deleted (here or in another browser) must not stay on screen.
  const notice = libraryNotice.value;
  useEffect(() => {
    const gone = notice && (notice.change === "clear" || notice.change === "delete");
    if (gone && (notice.change === "clear" || notice.runs.includes(shownResults.peek()?.run))) shownResults.value = null;
    if (gone && (notice.change === "clear" || notice.runs.includes(selectedKeyup.peek()?.run))) selectedKeyup.value = null;
  }, [notice]);

  // A project switch, made here or on another device, clears the Bench: it only shows the selected project. This is a
  // user action, announced by the notice under the band. The precedent is the delete above, which also clears
  // results shown in another browser.
  const project = serverState.value.project?.value;
  const lastProject = useRef(null);
  useEffect(() => {
    if (!project?.id) return;
    const before = lastProject.current;
    lastProject.current = { id: project.id, name: project.name ?? project.id };
    if (before && before.id !== project.id) {
      clearBench();
      switchNotice.value = { to: lastProject.current, from: before, here: wasSwitchedHere(project.id) };
    }
  }, [project?.id]);
  // A run starting is the Bench following something new: the notice has done its job.
  const followed = benchRun.value;
  useEffect(() => {
    if (followed) switchNotice.value = null;
  }, [followed?.project, followed?.id]);

  const [page, search = ""] = hash.slice(2).split("?");
  const query = new URLSearchParams(search);
  const route = hash.startsWith("#/") && views.has(page) ? page : "bench";
  const tabs = phone ? phoneTabs : desktopTabs;
  const active = !phone && (route === "live" || route === "results") ? "bench" : route;
  const View = views.get(route);
  return html`<${Shell} tabs=${tabs} active=${active} phone=${phone}>
    <${View} route=${route} phone=${phone} query=${query} />
  <//>`;
}

render(html`<${App} />`, document.querySelector("#workbench"));
connect();
