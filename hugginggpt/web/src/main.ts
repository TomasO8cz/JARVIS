import { createApp } from "vue";
import App from "./App.vue";
import router from "./router";
import "./assets/tailwind.css";
import "./assets/hud.css";
import { ASSISTANT_NAME } from "@/config";

document.title = ASSISTANT_NAME;

const app = createApp(App);

app.use(router).mount("#app");
