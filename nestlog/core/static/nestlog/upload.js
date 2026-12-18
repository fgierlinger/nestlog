// Drop files on a panel with data-drop-upload="<file input id>" to upload them all at once.
// Without this script the Upload button and the "choose files" label still work.
let depth = 0;
const zoneOf = (event) => event.target.closest?.("[data-drop-upload]");
const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");

document.addEventListener("dragenter", (event) => {
  const zone = zoneOf(event);
  if (!zone || !hasFiles(event)) return;
  depth += 1;
  zone.classList.add("dragging");
});
document.addEventListener("dragover", (event) => {
  if (zoneOf(event) && hasFiles(event)) event.preventDefault(); // allows the drop
});
document.addEventListener("dragleave", (event) => {
  const zone = zoneOf(event);
  if (!zone) return;
  depth = Math.max(0, depth - 1);
  if (depth === 0) zone.classList.remove("dragging");
});
document.addEventListener("drop", (event) => {
  const zone = zoneOf(event);
  if (!zone || !hasFiles(event)) return;
  event.preventDefault();
  depth = 0;
  zone.classList.remove("dragging");
  const input = document.getElementById(zone.dataset.dropUpload);
  if (!input || !event.dataTransfer.files.length) return;
  input.files = event.dataTransfer.files;
  zone.querySelector(".drop-busy")?.removeAttribute("hidden");
  input.form.submit();
});
// Files dropped elsewhere on the page must not open in the browser instead.
window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => event.preventDefault());
