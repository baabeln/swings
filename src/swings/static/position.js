"use strict";

const form = document.getElementById("position-form");
const preview = document.getElementById("contract-preview");
const contractFields = ["symbol", "side", "strike", "expiry"];
const identityFields = ["contract", ...contractFields];
const drafts = new Map();
let activeSource = form.elements.namedItem("identity_source").value;
let revision = 0;
let timer;

function showPreview(message, invalid = false) {
  preview.textContent = message;
  preview.classList.toggle("form-error", invalid);
}

async function resolveIdentity(data, currentRevision) {
  try {
    const response = await fetch("/positions/identity", {
      method: "POST",
      body: data,
      headers: { Accept: "application/json" },
    });
    if (currentRevision !== revision) return;
    if (response.redirected || !response.headers.get("content-type")?.includes("application/json")) {
      throw new Error("Session or server unavailable");
    }
    const result = await response.json();
    if (currentRevision !== revision) return;
    if (!response.ok) {
      showPreview(result.error || "Contract could not be resolved. Check your inputs.", true);
      return;
    }
    for (const name of identityFields) {
      form.elements.namedItem(name).value = result[name];
    }
    showPreview(
      `${result.symbol} · ${result.expiry} · $${result.strike} ${result.side} · ${result.contract}`,
    );
  } catch {
    if (currentRevision === revision) {
      showPreview("Preview unavailable. Save to validate your inputs, or reload if your session expired.", true);
    }
  }
}

function updateIdentity() {
  const currentRevision = ++revision;
  clearTimeout(timer);
  const source = form.elements.namedItem("identity_source").value;
  const fromContract = source === "contract";
  const sourceFields = fromContract ? ["contract"] : contractFields;
  if (source !== activeSource) {
    const previousFields = activeSource === "contract" ? ["contract"] : contractFields;
    drafts.set(activeSource, previousFields.map((name) => [name, form.elements.namedItem(name).value]));
    for (const [name, value] of drafts.get(source) || []) {
      const field = form.elements.namedItem(name);
      if (!field.value) field.value = value;
    }
    activeSource = source;
  }
  for (const name of identityFields) {
    const field = form.elements.namedItem(name);
    const isSource = sourceFields.includes(name);
    field.disabled = !isSource;
    field.required = isSource;
    if (!isSource) field.value = "";
  }
  if (!fromContract && !form.elements.namedItem("side").value) {
    form.elements.namedItem("side").value = "call";
  }
  if (sourceFields.some((name) => !form.elements.namedItem(name).value.trim())) {
    showPreview(fromContract ? "Paste an OCC identity to fill the contract details." : "Enter underlying, side, strike and expiration to generate the OCC identity.");
    return;
  }
  showPreview("Checking contract...");
  const data = new FormData();
  for (const name of ["csrf", "identity_source", ...sourceFields]) {
    data.set(name, form.elements.namedItem(name).value);
  }
  timer = setTimeout(() => resolveIdentity(data, currentRevision), 200);
}

form.addEventListener("input", (event) => {
  if (identityFields.includes(event.target.name) || event.target.name === "identity_source") {
    updateIdentity();
  }
});
updateIdentity();
