// Touch screens: keep the Insights chart tooltip from hanging on the screen while scrolling.
//
// The tooltip (frappe-ui, `data-slot="chart-tooltip"`) is `position: fixed` at the finger's
// screen position. On a phone echarts maps every touchmove to a mousemove, so a scroll that
// starts on a chart keeps re-opening it, and nothing closes it when the finger lifts. The
// reading then stays pinned to the screen over whatever scrolls under it.
//
// Desk dashboards are Insights islands: each one is mounted in a shadow root
// (`.frappe-island`) and the tooltip is portalled into a popover inside it. So the hide rule
// is put inside every island's shadow root (page CSS does not cross it), and a touch is matched
// to a chart through `composedPath()` (the event target is retargeted to the island host).
//
// This only hides the tooltip; it does not touch Insights or frappe-ui. It is hidden on a
// scroll and on a tap outside a chart, and shown again by the next tap on a chart. Mouse use is
// left alone: moving a mouse clears the flag.
(function () {
	const STYLE_ID = "ury-chart-tip-touch";
	const RULE = '[data-slot="chart-tooltip"] { display: none !important; }';
	const CHART_SLOTS = ["chart-plot", "chart-container"];
	let touching = false;
	let hidden = false;

	function roots() {
		const out = [document];
		document.querySelectorAll(".frappe-island").forEach((host) => {
			if (host.shadowRoot) out.push(host.shadowRoot);
		});
		return out;
	}

	function set(hide) {
		hidden = hide;
		roots().forEach((root) => {
			let style = root.getElementById
				? root.getElementById(STYLE_ID)
				: root.querySelector("#" + STYLE_ID);
			if (!style) {
				style = document.createElement("style");
				style.id = STYLE_ID;
				(root === document ? document.head : root).appendChild(style);
			}
			style.textContent = hide ? RULE : "";
		});
	}

	function onChart(e) {
		const path = e.composedPath ? e.composedPath() : [e.target];
		return path.some(
			(el) => el && el.getAttribute && CHART_SLOTS.includes(el.getAttribute("data-slot"))
		);
	}

	document.addEventListener(
		"touchstart",
		(e) => {
			touching = true;
			set(!onChart(e));
		},
		{ capture: true, passive: true }
	);

	window.addEventListener(
		"scroll",
		() => {
			if (touching && !hidden) set(true);
		},
		{ capture: true, passive: true }
	);

	document.addEventListener(
		"pointermove",
		(e) => {
			if (e.pointerType === "mouse" && touching) {
				touching = false;
				set(false);
			}
		},
		{ passive: true }
	);
})();
