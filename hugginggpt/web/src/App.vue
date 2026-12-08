<script setup lang="ts">
import HudEmblem from "@/components/HudEmblem.vue";
</script>

<template>
  <!-- the big turning reticle behind the chat (decoration only) -->
  <div class="hud-backdrop" aria-hidden="true"><HudEmblem /></div>
  <div class="hud-sweep" aria-hidden="true"></div>
  <Suspense>
    <RouterView />
  </Suspense>
</template>

<style></style>
