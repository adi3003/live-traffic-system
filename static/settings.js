// The pages Settings and Speed.
function settingInput(field) {
  if (field.kind === "yes/no") return make("input", { type: "checkbox", checked: field.value });
  const input = field.choices.length ? make("select", {}, ...field.choices.map((choice) => make("option", { value: choice, textContent: choice }))) : make("input", { type: "number", step: "any", min: field.low, max: field.high });
  input.value = field.value;
  return input;
}

async function showSettings() {
  const fields = await getJson("/api/settings"), inputs = new Map();
  const rows = fields.map((field) => {
    const input = settingInput(field);
    input.id = `setting-${field.name}`;
    inputs.set(field, input);
    const row = make("div", { className: "setting" }, make("label", { htmlFor: input.id, textContent: field.label }), input);
    if (field.help) row.append(make("small", { textContent: field.help }));
    return row;
  });
  const read = (field, input) => (field.kind === "yes/no" ? input.checked : field.kind === "number" ? (input.value === "" ? null : Number(input.value)) : input.value);
  const save = makeButton("Save", () => attempt(async () => {
    await sendJson("PUT", "/api/settings", Object.fromEntries([...inputs].map(([field, input]) => [field.name, read(field, input)])));
    setStatus("Saved. The new settings are used from now on.");
  }), false);
  $("settings").replaceChildren(make("div", { className: "card wide" }, make("h2", { textContent: "Settings" }), ...rows, make("div", { className: "row" }, save)));
}

function fillSpeed({ test, model }) {
  const box = $("speed-result");
  if (!test) box.replaceChildren(make("p", { className: "soft", textContent: "The test did not run on this computer yet." }));
  else box.replaceChildren(makeTable(["Model", "Engine", "Processor cores", "One look (ms)", "Looks per second"], test.rows.map((row) => [row.model, row.engine, row.threads, row.ms, row.per_second])),
    make("p", { className: "soft", textContent: `Measured on ${test.at}. All cameras share these looks: with 12 looks per second, two cameras can have 6 each.` }));
  const facts = Object.entries(model).filter(([, value]) => typeof value !== "object").flatMap(([name, value]) => [make("dt", { textContent: name }), make("dd", { textContent: value })]);
  $("speed-model").replaceChildren(...(facts.length ? [make("h2", { textContent: "The model" }), make("dl", {}, ...facts)] : []));
}

const showSpeed = async () => fillSpeed(await getJson("/api/speed"));
$("run-speed").addEventListener("click", () => attempt(async () => {
  $("run-speed").disabled = true;
  try { fillSpeed(await (await callApi("/api/speed", { method: "POST" })).json()); } finally { $("run-speed").disabled = false; }
}, "Measuring…"));
