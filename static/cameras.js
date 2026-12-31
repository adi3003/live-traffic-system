// The page Cameras: add, change and delete cameras, and draw the counting line on the picture.
const SHAPES = [
  { name: "line", label: "Counting line", points: 2, colour: "#ffc800", hint: "Click the two ends of the line across the road. The wheels of a vehicle must cross it." },
  { name: "road", label: "Road area", colour: "#4cc3ff", hint: "Click the corners of the road. Then only this part is looked at, so parked cars next to it do not count. Without corners the whole picture is used." },
];
const board = { id: 0, setup: {}, shape: SHAPES[0], image: new Image() };

function drawBoard() {
  const canvas = $("board"), pen = canvas.getContext("2d");
  if (!board.image.naturalWidth) return;
  [canvas.width, canvas.height] = [board.image.naturalWidth, board.image.naturalHeight];
  pen.drawImage(board.image, 0, 0);
  pen.lineWidth = Math.max(2, canvas.width / 320);
  pen.font = `600 ${Math.max(14, canvas.width / 40)}px system-ui`;
  for (const shape of SHAPES) {
    const points = (board.setup[shape.name] ?? []).map(([x, y]) => [x * canvas.width / 100, y * canvas.height / 100]);
    pen.strokeStyle = pen.fillStyle = shape.colour;
    pen.beginPath();
    points.forEach(([x, y], i) => (i ? pen.lineTo(x, y) : pen.moveTo(x, y)));
    if (points.length > 2) { pen.closePath(); pen.globalAlpha = 0.15; pen.fill(); pen.globalAlpha = 1; }
    pen.stroke();
    points.forEach(([x, y]) => { pen.beginPath(); pen.arc(x, y, pen.lineWidth * 2, 0, 7); pen.fill(); });
    if (shape.name === "line" && points.length === 2) writeSides(pen, points, canvas.width / 22);
  }
}

// Side A is on the left when you go from the first point to the second one.
function writeSides(pen, [[x1, y1], [x2, y2]], far) {
  const length = Math.hypot(x2 - x1, y2 - y1) || 1, middle = [(x1 + x2) / 2, (y1 + y2) / 2], left = [(y2 - y1) / length * far, -(x2 - x1) / length * far];
  pen.textAlign = "center";
  pen.textBaseline = "middle";
  pen.fillText("A", middle[0] + left[0], middle[1] + left[1]);
  pen.fillText("B", middle[0] - left[0], middle[1] - left[1]);
}

function chooseShape(shape) {
  board.shape = shape;
  [...$("shapes").children].forEach((button, i) => button.classList.toggle("quiet", SHAPES[i] !== shape));
  $("hint").textContent = shape.hint;
}

function clickBoard(event) {
  const area = $("board").getBoundingClientRect(), { name, points: most } = board.shape, points = board.setup[name] ?? [];
  const point = [(event.clientX - area.left) / area.width, (event.clientY - area.top) / area.height].map((share) => Math.round(1000 * Math.min(1, Math.max(0, share))) / 10);
  board.setup[name] = most && points.length >= most ? [point] : [...points, point];
  drawBoard();
}

function openCamera(camera) {
  Object.assign(board, { id: camera?.id ?? 0, setup: structuredClone(camera?.setup ?? {}) });
  $("camera-form").hidden = false;
  $("camera-title").textContent = camera ? camera.name : "New camera";
  $("camera-name").value = camera?.name ?? "";
  $("camera-address").value = camera?.address ?? "";
  $("camera-drawing").hidden = true;
  if (camera?.active) {
    $("camera-allowed").value = board.setup.allowed;
    chooseShape(SHAPES[0]);
    board.image.src = `/api/cameras/${camera.id}/picture.jpg?at=${Date.now()}`;       // the drawing appears when the picture is there
  }
  $("camera-form").scrollIntoView({ block: "nearest" });
}

async function saveCamera() {
  const camera = { name: $("camera-name").value, address: $("camera-address").value };
  if (board.id) camera.setup = { ...board.setup, allowed: $("camera-allowed").value || "both" };
  const saved = await sendJson(board.id ? "PUT" : "POST", board.id ? `/api/cameras/${board.id}` : "/api/cameras", camera);
  $("camera-form").hidden = true;
  await showCameras();
  setStatus(board.id ? "Saved." : `${saved.name} was added. Look at the page Live. When a picture is there, press Change to draw the counting line.`);
}

function cameraRow(camera) {
  const change = (what) => attempt(async () => { await sendJson("PUT", `/api/cameras/${camera.id}`, what); await showCameras(); });
  const remove = () => attempt(async () => {
    if (!confirm(`Delete ${camera.name} with its history, alerts and pictures?`)) return;
    await callApi(`/api/cameras/${camera.id}`, { method: "DELETE" });
    $("camera-form").hidden = true;
    await showCameras();
  });
  return make("div", { className: "camera" }, make("div", {}, make("b", { textContent: camera.name }), make("br"), make("span", { className: "soft", textContent: camera.address + (camera.active ? "" : " · switched off") })),
    make("div", { className: "row" }, makeButton("Change", () => openCamera(camera)), makeButton(camera.active ? "Switch off" : "Switch on", () => change({ active: !camera.active })), makeButton("Delete", remove)));
}

async function showCameras() {
  const cameras = await getJson("/api/cameras");
  $("camera-list").replaceChildren(...cameras.map(cameraRow));
  if (!cameras.length) $("camera-list").append(make("p", { className: "soft", textContent: "No cameras yet." }));
  await showSamples($("more-samples"));
}

board.image.addEventListener("load", () => { $("camera-drawing").hidden = false; drawBoard(); });
board.image.addEventListener("error", () => { $("camera-drawing").hidden = true; setStatus("There is no picture from this camera yet, so the counting line cannot be drawn now."); });
$("shapes").append(...SHAPES.map((shape) => makeButton(shape.label, () => { board.setup[shape.name] = []; chooseShape(shape); drawBoard(); })));
$("board").addEventListener("click", clickBoard);
$("new-camera").addEventListener("click", () => openCamera(null));
$("cancel-camera").addEventListener("click", () => { $("camera-form").hidden = true; });
$("save-camera").addEventListener("click", () => attempt(saveCamera));
