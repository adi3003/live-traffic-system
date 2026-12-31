// The page Alerts: a person looks at every picture and says if the alert was right.
function alertCard(alert) {
  const time = alert.kind === "wrong way" ? alert.at : `${alert.at} to ${alert.ended.slice(11) || "now"}`;
  const buttons = [["Right", "confirmed"], ["False alarm", "false alarm"]].map(([title, state]) => {
    const button = makeButton(title, () => attempt(async () => { await sendJson("PATCH", `/api/alerts/${alert.id}`, { state }); await showAlerts(); }));
    button.disabled = alert.state === state;
    return button;
  });
  const card = make("article", { className: "event" });
  if (alert.picture) card.append(make("img", { src: `/pictures/${alert.picture}`, alt: alert.text, loading: "lazy" }));
  card.append(make("div", {}, make("b", { textContent: alert.kind }), make("p", { textContent: alert.text }), make("p", { className: "soft", textContent: `${time} · ${alert.camera_name}` }),
    make("span", { className: alert.state === "false alarm" ? "tag bad" : "tag", textContent: alert.state }), make("div", { className: "row" }, ...buttons)));
  return card;
}

async function showAlerts() {
  const chosen = $("alert-kind").value;
  const reply = await getJson(`/api/alerts?${new URLSearchParams({ state: $("alert-state").value, kind: chosen })}`);
  $("alert-kind").replaceChildren(make("option", { value: "", textContent: "all" }), ...reply.kinds.map((kind) => make("option", { value: kind, textContent: kind })));
  $("alert-kind").value = chosen;
  const add = (rows) => rows.reduce((sum, row) => sum + row.count, 0);
  const checked = add(reply.counts.filter((row) => row.state !== "new")), right = add(reply.counts.filter((row) => row.state === "confirmed"));
  $("alert-count").textContent = !reply.alerts.length ? "No alerts." : checked ? `${right} of ${checked} checked alerts were right.` : "Tell the system which alerts were right. The share is then shown here.";
  $("alert-list").replaceChildren(...reply.alerts.map(alertCard));
}

["alert-state", "alert-kind"].forEach((id) => $(id).addEventListener("change", () => attempt(showAlerts)));
