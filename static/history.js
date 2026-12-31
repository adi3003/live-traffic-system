// The page History: vehicles per hour, or per day for more than three days.
async function showHistory() {
  const cameras = await getJson("/api/cameras"), choice = $("history-camera"), before = choice.value;
  choice.replaceChildren(make("option", { value: 0, textContent: "all cameras" }), ...cameras.map((camera) => make("option", { value: camera.id, textContent: camera.name })));
  choice.value = cameras.some((camera) => String(camera.id) === before) ? before : 0;
  const query = new URLSearchParams({ camera: choice.value, start: $("history-start").value, end: $("history-end").value });
  $("history-csv").href = `/api/history.csv?${query}`;
  const reply = await getJson(`/api/history?${query}`);
  const severalDays = new Set(reply.rows.map((row) => row.time.slice(0, 10))).size > 1;
  const rows = reply.rows.map((row) => ({ ...row, label: row.time.slice(reply.slot === "day" || severalDays ? 5 : 11) }));
  $("history-totals").replaceChildren(makeStats([[reply.a_to_b + reply.b_to_a, "vehicles"], [reply.a_to_b, "A to B"], [reply.b_to_a, "B to A"], [reply.busiest || "–", `busiest ${reply.slot}`]]));
  drawChart($("history-chart"), rows, [{ key: "a_to_b", name: "A to B" }, { key: "b_to_a", name: "B to A" }]);
  $("history-types").replaceChildren(makeTable(["Kind", "A to B", "B to A"], reply.types.map((row) => [row.type, row.a_to_b, row.b_to_a])));
  drawChart($("history-watched"), rows, [{ key: "minutes_watched", name: "Minutes watched" }], { unit: "min", height: 150 });
}

["history-camera", "history-start", "history-end"].forEach((id) => $(id).addEventListener("change", () => attempt(showHistory)));
