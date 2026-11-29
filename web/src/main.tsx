import {createRoot} from "react-dom/client";
import "./styles/app.css";
import "./styles/live.css";
import "./styles/history.css";
import "./styles/responsive.css";
import "./styles/intro.css";
import "./styles/ux.css";
import "./styles/sidebar.css";
import "./styles/journey.css";
import {App} from "./App";

// No StrictMode: the stage and LIVE engines drive the DOM imperatively and must mount exactly once.
createRoot(document.getElementById("root")!).render(<App />);
