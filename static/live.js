// The page Live: the newest picture of every camera, and its numbers once a second.
const live = { cards: new Map(), timer: null, failed: false };
const TOO_SLOW = 3;                      // looks per second. The README shows how well the system counts with fewer looks

const isLiveOpen = () => !$("live").hidden && !document.hidden;

function makeLiveCard(camera) {
  const part = (tag, name) => make(tag, { className: name });
  const card = { name: camera.name, box: part("article", "card"), image: make("img", { alt: `Live picture of ${camera.name}` }), state: part("span", "tag"), stats: part("div", ""), facts: part("p", "soft"), warning: part("p", "warning"), url: "" };
  card.box.append(make("h2", {}, camera.name, card.state), card.image, card.stats, card.facts, card.warning);
  return card;
}

function fillLiveCard(card, camera) {
  const words = { live: "live", connecting: "connecting…", lost: `lost since ${camera.since.slice(11)}` };
  card.state.textContent = words[camera.state];
  card.state.className = camera.state === "lost" ? "tag bad" : "tag";
  card.stats.replaceChildren(makeStats([[camera.vehicles, "on the road now"], [camera.today["A to B"], "A to B today"], [camera.today["B to A"], "B to A today"]]));
  const saved = camera.looks ? Math.round(100 * camera.still / camera.looks) : 0;
  const facts = [`${camera.looks_per_second} looks and ${camera.pictures_per_second} pictures per second`];
  if (camera.delay_ms !== null) facts.push(`shown after ${Math.round(camera.delay_ms)} ms`);
  if (saved) facts.push(`${saved}% of the looks needed no model`);
  if (camera.interruptions) facts.push(`${camera.interruptions} interruptions`);
  card.facts.textContent = facts.join(" · ");
  const warnings = [...camera.alerts];
  if (camera.state === "live" && camera.looks > 20 && camera.looks_per_second < TOO_SLOW) warnings.push("this computer is too slow to count well with so many cameras");
  card.warning.textContent = warnings.join(" · ");
  card.warning.hidden = !warnings.length;
}

// Ask for the next picture as soon as the last one is there. The server waits until it has a newer one.
async function playPictures(card, number) {
  let last = 0;
  while (live.cards.get(number) === card) {
    try {
      const reply = isLiveOpen() ? await fetch(`/api/live/${number}.jpg?after=${last}`) : null;
      if (reply?.status === 200) {
        last = Number(reply.headers.get("X-Picture"));
        const url = URL.createObjectURL(await reply.blob());
        card.image.src = url;
        URL.revokeObjectURL(card.url);
        card.url = url;
      } else await new Promise((resolve) => setTimeout(resolve, 300));
    } catch { await new Promise((resolve) => setTimeout(resolve, 2000)); }       // the program was stopped
  }
}

async function showLive() {
  clearTimeout(live.timer);
  if (!isLiveOpen()) return;
  try {
    const reply = await getJson("/api/live");
    if (live.failed) setStatus("");
    live.failed = false;
    $("live-problem").textContent = reply.problem;
    $("live-problem").hidden = !reply.problem;
    for (const number of live.cards.keys()) if (!reply.cameras.some((camera) => camera.id === number)) live.cards.delete(number);
    for (const camera of reply.cameras) {
      if (live.cards.get(camera.id)?.name !== camera.name) {
        live.cards.set(camera.id, makeLiveCard(camera));
        playPictures(live.cards.get(camera.id), camera.id);
      }
      fillLiveCard(live.cards.get(camera.id), camera);
    }
    const boxes = [...live.cards.values()].map((card) => card.box);
    if (boxes.length !== $("live-cameras").children.length || boxes.some((box) => !box.isConnected)) $("live-cameras").replaceChildren(...boxes);
    if (!reply.cameras.length && $("no-cameras").hidden) await showSamples($("samples"));
    $("no-cameras").hidden = reply.cameras.length > 0;
    $("live-model").textContent = reply.engine ? `Model ${reply.model} with ${reply.engine}: ${reply.model_ms ?? "–"} ms for one look.` : "";
    $("live-alerts").hidden = !reply.last_alerts.length;
    $("live-alerts-table").replaceChildren(makeTable(["Time", "Camera", "Kind", "What happened"], reply.last_alerts.map((alert) => [alert.at, alert.camera_name, alert.kind, alert.text])));
  } catch (error) {
    live.failed = true;
    setStatus(error instanceof TypeError ? "The program does not answer. Is it still running?" : error.message, "error");
  }
  clearTimeout(live.timer);           // the page can have been opened twice in the meantime
  live.timer = setTimeout(showLive, 1000);
}

document.addEventListener("visibilitychange", showLive);
