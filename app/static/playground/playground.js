"use strict";

const form = document.getElementById("playground-form");
const button = document.getElementById("send-button");
const label = document.getElementById("button-label");
const note = document.getElementById("mode-note");
const status = document.getElementById("status");
const error = document.getElementById("error");
const answer = document.getElementById("answer");
let busy = false;
const isMock = () => form.elements.mode.value === "mock";
const show = (id, value) => { document.getElementById(id).textContent = value; };
const number = value => value == null ? "—" : new Intl.NumberFormat("pl-PL").format(value);

function updateMode() {
  note.dataset.mode = isMock() ? "mock" : "openai";
  note.textContent = isMock()
    ? "Mock nie łączy się z OpenAI. Tokeny i czas są symulowane, koszt wynosi 0 USD."
    : "Tryb OpenAI jest płatny. Zapytanie do modelu z konfiguracji serwera zostanie wysłane wyłącznie po kliknięciu przycisku.";
  label.textContent = isMock() ? "Przetestuj w trybie mock" : "Wyślij do OpenAI";
}

function setBusy(value) {
  busy = value;
  form.querySelectorAll("input, textarea, button").forEach(element => { element.disabled = value; });
  button.setAttribute("aria-busy", String(value));
  if (value) label.textContent = "Wysyłanie…";
  else updateMode();
}

form.addEventListener("submit", event => event.preventDefault());
form.querySelectorAll('[name="mode"]').forEach(input => input.addEventListener("change", updateMode));
button.addEventListener("click", async () => {
  if (busy || !form.reportValidity()) return;
  const payload = {
    instructions: form.elements.instructions.value,
    ticket: form.elements.ticket.value,
    max_output_tokens: Number(form.elements.max_output_tokens.value),
    mock: isMock(),
  };
  error.hidden = true;
  answer.textContent = "Oczekiwanie na odpowiedź…";
  answer.classList.add("empty");
  status.textContent = payload.mock ? "Przygotowywanie odpowiedzi mock…" : "Oczekiwanie na OpenAI…";
  ["model", "elapsed", "cost", "input-tokens", "output-tokens", "cached-tokens", "total-tokens"].forEach(id => show(id, "—"));
  document.getElementById("pricing-info").hidden = true;
  document.getElementById("result-mode").hidden = true;
  show("cost-note", "");
  setBusy(true);
  try {
    const response = await fetch("/playground/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : "Sprawdź treść, instrukcje i limit tokenów. Serwer odrzucił niepoprawne dane.");
    }
    answer.textContent = data.text || "Limit odpowiedzi został osiągnięty bez wygenerowania tekstu. Możesz zwiększyć limit i ponownie kliknąć przycisk.";
    answer.classList.remove("empty");
    status.textContent = data.status === "incomplete" ? "Odpowiedź nieukończona — sprawdź limit tokenów." : (data.mock ? "Gotowe — symulacja bez wywołania API" : "Gotowe — odpowiedź OpenAI");
    const badge = document.getElementById("result-mode");
    badge.hidden = false;
    badge.dataset.mode = data.mock ? "mock" : "openai";
    badge.textContent = data.mock ? "MOCK" : "OPENAI";
    show("model", data.model);
    show("elapsed", `${(data.elapsed_ms / 1000).toLocaleString("pl-PL", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} s${data.mock ? " · symulacja" : ""}`);
    show("cost", data.estimated_cost_usd == null ? "Brak wyceny" : `${data.estimated_cost_usd.toLocaleString("pl-PL", { minimumFractionDigits: 6, maximumFractionDigits: 8 })} USD`);
    show("input-tokens", number(data.input_tokens));
    show("output-tokens", number(data.output_tokens));
    show("cached-tokens", number(data.cached_input_tokens));
    show("total-tokens", number(data.total_tokens));
    show("cost-note", data.cost_note);
    if (data.pricing_date) {
      document.getElementById("pricing-info").hidden = false;
      show("pricing-date", data.pricing_date);
    }
  } catch (failure) {
    error.textContent = failure instanceof TypeError ? "Nie udało się połączyć z serwerem. Zapytanie nie zostało ponowione." : failure.message;
    error.hidden = false;
    answer.textContent = "Brak odpowiedzi. Możesz poprawić dane i ponownie kliknąć przycisk.";
    status.textContent = "Zapytanie nie powiodło się";
  } finally {
    setBusy(false);
  }
});
