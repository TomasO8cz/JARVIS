<script setup lang="ts">
// The ORION emblem: rings with ticks around the Orion constellation (same design as ORION Hub).
const ORION: [number, number, number][] = [
  [0.47, 0.06, 1.3], [0.27, 0.20, 2.3], [0.63, 0.25, 1.8], [0.40, 0.53, 1.6], [0.47, 0.51, 1.7],
  [0.54, 0.48, 1.6], [0.37, 0.84, 1.6], [0.70, 0.80, 2.4],
];
const LINES: [number, number][] = [[0, 1], [0, 2], [1, 3], [2, 5], [3, 4], [4, 5], [3, 6], [5, 7]];
const s = 34, o = 50 - s / 2;
const stars = ORION.map(([x, y, r]) => ({ x: o + x * s, y: o + y * s, r: r * 0.55 }));
const lines = LINES.map(([a, b]) => ({ x1: stars[a].x, y1: stars[a].y, x2: stars[b].x, y2: stars[b].y }));
</script>

<template>
  <svg class="hud-emblem" viewBox="0 0 100 100" aria-hidden="true">
    <circle class="e-ring e-ticks" cx="50" cy="50" r="47" />
    <circle class="e-ring e-outer" cx="50" cy="50" r="43" />
    <circle class="e-ring e-seg" cx="50" cy="50" r="38.5" />
    <circle class="e-ring e-arc" cx="50" cy="50" r="33.5" />
    <circle class="e-ring e-dots" cx="50" cy="50" r="29" />
    <circle class="e-core" cx="50" cy="50" r="26" />
    <g class="e-lines"><line v-for="(l, i) in lines" :key="i" v-bind="l" /></g>
    <circle v-for="(p, i) in stars" :key="'s' + i" :class="['e-star', { warm: i === 1 }]" :cx="p.x" :cy="p.y" :r="p.r" />
  </svg>
</template>
