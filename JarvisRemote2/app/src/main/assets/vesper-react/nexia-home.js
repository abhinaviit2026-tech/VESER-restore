(() => {
    const artwork = document.getElementById("nexia-artwork");
    let state = { speaking: false, listening: false };
    const apply = () => {
        window.VesperUI?.setLiveState(state.speaking, state.listening);
        artwork.contentWindow?.postMessage({
            type: "vesper-state",
            state: state.speaking ? 3 : state.listening ? 1 : 0
        }, location.origin);
    };
    window.setVesperHomeState = (speaking, listening) => {
        state = { speaking, listening };
        apply();
    };
    artwork.addEventListener("load", apply);
    const skipIntro = new URLSearchParams(location.search).has("resume");
    artwork.src = "../nexia/index.html?embedded=1" + (skipIntro ? "&resume=1" : "");
    document.addEventListener("DOMContentLoaded", apply, { once: true });
})();
