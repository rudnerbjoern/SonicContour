// SPDX-License-Identifier: GPL-3.0-only
"use strict";

const audio = document.getElementById("audio");
const play = document.getElementById("play");
const seek = document.getElementById("seek");
const elapsed = document.getElementById("time");
const cursor = document.querySelector(".cursor");
const sections = Array.from(document.querySelectorAll(".sections button"));
const highlight = document.querySelector(".highlight");
let currentSection;
let frame;

function markSection(position) {
  const section = sections.findLast(button => Number(button.dataset.start) <= position);
  if (!section || section === currentSection) return;
  currentSection?.removeAttribute("aria-current");
  currentSection = section;
  section.setAttribute("aria-current", "true");
  highlight.style.left = 100 * Number(section.dataset.start) / Number(seek.max) + "%";
  highlight.style.width = section.style.width;
}

function sync() {
  cancelAnimationFrame(frame);
  const position = Math.min(audio.currentTime, Number(seek.max));
  markSection(position);
  seek.value = position;
  elapsed.textContent = position.toFixed(2);
  cursor.style.left = 100 * position / seek.max + "%";
  if (!audio.paused) frame = requestAnimationFrame(sync);
}

function updateButton() {
  play.setAttribute("aria-label", audio.paused ? "Play demo" : "Pause demo");
  play.querySelector("path").setAttribute("d",
    audio.paused ? "M7 3v18l14-9z" : "M5 4h5v16H5zM14 4h5v16h-5z");
  sync();
}

function unavailable() {
  document.getElementById("note").textContent = "Audio playback is unavailable. You can still download the analysis.";
}

audio.onplay = audio.onpause = updateButton;
audio.onseeked = audio.onended = sync;
audio.onerror = unavailable;
play.onclick = () => {
  if (audio.paused) audio.play().catch(unavailable);
  else audio.pause();
};
seek.oninput = () => {
  audio.currentTime = seek.valueAsNumber;
  sync();
};
for (const section of sections) {
  section.onclick = () => {
    audio.currentTime = Number(section.dataset.start);
    sync();
    if (audio.paused) audio.play().catch(unavailable);
  };
}
markSection(0);

// Keep the short example seekable even on a preview server without range requests.
async function loadDemo() {
  const response = await fetch(audio.dataset.src);
  if (!response.ok) throw new Error("Missing demo recording");
  audio.onloadedmetadata = () => {
    play.disabled = seek.disabled = false;
    for (const section of sections) section.disabled = false;
  };
  audio.src = URL.createObjectURL(await response.blob());
}

loadDemo().catch(unavailable);
