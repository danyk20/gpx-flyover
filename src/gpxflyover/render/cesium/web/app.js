// gpxflyover CesiumJS renderer, core (WP-06). Plain script, no build step.
// Contract: docs/plan/03-cesium-js-api.md §3-§8. Angles in degrees and heights in metres (renderer frame)
// cross the boundary; this file converts them to radians where Cesium needs it.
"use strict";
(function () {
  const SWISSTOPO_TERRAIN = "https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/";
  const SWISSTOPO_IMAGERY =
    "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg";
  const SWISSTOPO_RECTANGLE = [5.9, 45.8, 10.6, 47.9]; // tiles outside Switzerland return HTTP 400 (G0)
  const SWISSTOPO_BASE_COLOR = "#3a4236";
  const TILESET_TIMEOUT_MS = 60000;
  const SAMPLE_TIMEOUT_MS = 120000;
  const PUMP_INTERVAL_MS = 50;
  const FAIL_ALPHA = 0.35; // remaining track seen through terrain
  const TRAVELLED_FAIL_ALPHA = 0.5; // travelled track seen through trees and ridges
  const HALO_ALPHA = 0.35;
  const UI_LABELS = new Set(["Data attribution"]);

  const state = {
    viewer: null,
    tileset: null,
    provider: null,
    cfg: null,
    terrain: null,
    track: { positions: [], segments: [] },
    remaining: null, // PrimitiveCollection with the remaining track
    travelled: null, // PrimitiveCollection with the travelled track
    travelledKey: null,
    markerCollection: null,
    halo: null,
    core: null,
    seenAttribution: [], // every data-attribution line seen on this page; never dropped (provider terms)
  };

  // ------------------------------------------------------------------ small helpers
  function rgba(c, alpha) {
    const a = alpha === undefined ? c[3] / 255 : alpha;
    return new Cesium.Color(c[0] / 255, c[1] / 255, c[2] / 255, a);
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function withTimeout(promise, ms, label) {
    let timer;
    const expired = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(label + " timed out after " + ms + " ms")), ms);
    });
    return Promise.race([promise, expired]).finally(() => clearTimeout(timer));
  }

  function requireViewer() {
    if (!state.viewer) throw new Error("viewer is not initialised; call init() first");
    return state.viewer;
  }

  function webglInfo(viewer) {
    let gl = null;
    try {
      gl = viewer.scene.context._gl;
    } catch (e) {
      gl = null;
    }
    if (!gl) {
      const canvas = document.createElement("canvas");
      gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
    }
    if (!gl) return { vendor: null, renderer: null };
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    return {
      vendor: gl.getParameter(ext ? ext.UNMASKED_VENDOR_WEBGL : gl.VENDOR),
      renderer: gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER),
    };
  }

  // ------------------------------------------------------------------ providers and viewer
  async function setupCesium() {
    const terrain = await Cesium.createWorldTerrainAsync({ requestVertexNormals: true, requestWaterMask: true });
    const baseLayer = Cesium.ImageryLayer.fromWorldImagery({ style: Cesium.IonWorldImageryStyle.AERIAL });
    return { terrain, baseLayer };
  }

  async function setupSwisstopo() {
    const terrain = await Cesium.CesiumTerrainProvider.fromUrl(SWISSTOPO_TERRAIN, {
      requestVertexNormals: true,
      credit: new Cesium.Credit("\u00a9 swisstopo", true),
    });
    const imagery = new Cesium.UrlTemplateImageryProvider({
      url: SWISSTOPO_IMAGERY,
      maximumLevel: 20,
      rectangle: Cesium.Rectangle.fromDegrees(...SWISSTOPO_RECTANGLE),
      credit: new Cesium.Credit("\u00a9 swisstopo", true),
    });
    return { terrain, baseLayer: new Cesium.ImageryLayer(imagery) };
  }

  async function setupProvider(cfg) {
    if (cfg.provider === "cesium") return setupCesium();
    if (cfg.provider === "swisstopo") return setupSwisstopo();
    if (cfg.provider === "google3d") return { terrain: null, baseLayer: false };
    throw new Error("unknown provider " + cfg.provider);
  }

  function viewerOptions(cfg, setup) {
    const options = {
      baseLayer: setup.baseLayer,
      animation: false,
      timeline: false,
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: false,
      navigationHelpButton: false,
      fullscreenButton: false,
      infoBox: false,
      selectionIndicator: false,
      projectionPicker: false,
      useDefaultRenderLoop: false,
      requestRenderMode: false,
      shouldAnimate: false,
      contextOptions: { webgl: { preserveDrawingBuffer: true, alpha: false } },
      msaaSamples: cfg.quality.msaa,
    };
    if (cfg.provider === "google3d") options.globe = false;
    else options.terrainProvider = setup.terrain;
    return options;
  }

  function configureViewer(viewer, cfg) {
    viewer.useBrowserRecommendedResolution = false;
    viewer.resolutionScale = 1.0;
    viewer.clock.shouldAnimate = false;
    viewer.scene.screenSpaceCameraController.enableInputs = false;
    viewer.scene.postProcessStages.fxaa.enabled = cfg.quality.fxaa;
    const globe = viewer.scene.globe;
    if (!globe) return;
    globe.depthTestAgainstTerrain = true;
    globe.maximumScreenSpaceError = cfg.quality.globeSse;
    globe.tileCacheSize = cfg.quality.tileCacheSize;
    globe.preloadSiblings = true;
    if (cfg.provider === "swisstopo") globe.baseColor = Cesium.Color.fromCssColorString(SWISSTOPO_BASE_COLOR);
  }

  // Cesium rejects with a RequestErrorEvent (not an Error), which reaches Python as a bare minified class name.
  function googleTilesetError(err, cfg) {
    const status = err && (err.statusCode || (err.response && err.response.status));
    const via = cfg.googleKey ? "with the Google Maps API key" : "through Cesium ion";
    let message = "Google Photorealistic 3D Tiles could not be loaded " + via;
    if (status) message += " (HTTP " + status + ")";
    if (err instanceof Error && err.message) message += ": " + err.message;
    if (cfg.googleKey) {
      message +=
        ". Check that the key's Google Cloud project has the Map Tiles API enabled and billing linked, " +
        'or set renderer.google_tiles_via to "ion".';
    }
    return message;
  }

  async function addGoogleTileset(cfg) {
    if (cfg.googleKey) Cesium.GoogleMaps.defaultApiKey = cfg.googleKey; // key path; ion path uses the ion token
    let tileset;
    try {
      tileset = await withTimeout(
        Cesium.createGooglePhotorealistic3DTileset({ onlyUsingWithGoogleGeocoder: true, showCreditsOnScreen: true }),
        TILESET_TIMEOUT_MS,
        "createGooglePhotorealistic3DTileset",
      );
    } catch (err) {
      throw new Error(googleTilesetError(err, cfg));
    }
    state.viewer.scene.primitives.add(tileset);
    tileset.maximumScreenSpaceError = cfg.quality.tilesetSse;
    state.tileset = tileset;
  }

  async function init(cfg) {
    state.cfg = cfg;
    state.provider = cfg.provider;
    if (cfg.ionToken) Cesium.Ion.defaultAccessToken = cfg.ionToken;
    const setup = await setupProvider(cfg);
    state.terrain = setup.terrain;
    state.viewer = new Cesium.Viewer("cesiumContainer", viewerOptions(cfg, setup));
    configureViewer(state.viewer, cfg);
    if (cfg.provider === "google3d") await addGoogleTileset(cfg);
    return {
      ok: true,
      cesiumVersion: Cesium.VERSION,
      webgl: webglInfo(state.viewer),
      provider: cfg.provider,
    };
  }

  // ------------------------------------------------------------------ height sampling
  function heightOrNull(c) {
    return c && typeof c.height === "number" && !Number.isNaN(c.height) ? c.height : null;
  }

  async function sampleGoogle(carts) {
    // Tiles load only while the scene renders, so keep rendering while the sample is pending (G0).
    const viewer = requireViewer();
    const pump = setInterval(() => viewer.render(), PUMP_INTERVAL_MS);
    try {
      return await withTimeout(viewer.scene.sampleHeightMostDetailed(carts), SAMPLE_TIMEOUT_MS, "sampleHeights");
    } finally {
      clearInterval(pump);
    }
  }

  async function sampleCartographics(carts) {
    if (state.provider === "google3d") return sampleGoogle(carts);
    if (state.provider === "swisstopo") {
      return Cesium.sampleTerrain(state.terrain, state.cfg.terrainSampleLevel, carts);
    }
    return Cesium.sampleTerrainMostDetailed(state.terrain, carts);
  }

  async function sampleHeights(points) {
    requireViewer();
    const carts = points.map(([lon, lat]) => Cesium.Cartographic.fromDegrees(lon, lat));
    const sampled = await sampleCartographics(carts);
    return sampled.map(heightOrNull);
  }

  // ------------------------------------------------------------------ track scene
  function buildTrack(track) {
    const positions = [];
    for (let i = 0; i < track.lon.length; i++) {
      positions.push(Cesium.Cartesian3.fromDegrees(track.lon[i], track.lat[i], track.h[i]));
    }
    return { positions, segments: segmentRanges(track.segment) };
  }

  // Inclusive index ranges of contiguous runs with the same segment id (runs of one point are dropped).
  function segmentRanges(segmentIds) {
    const ranges = [];
    let start = 0;
    for (let i = 1; i <= segmentIds.length; i++) {
      const boundary = i === segmentIds.length || segmentIds[i] !== segmentIds[start];
      if (!boundary) continue;
      if (i - start >= 2) ranges.push({ start, end: i - 1 });
      start = i;
    }
    return ranges;
  }

  function solidAppearance(color) {
    return new Cesium.PolylineMaterialAppearance({
      material: Cesium.Material.fromType("Color", { color }),
    });
  }

  function makeLine(positions, width, color, failColor) {
    const geometry = new Cesium.PolylineGeometry({
      positions,
      width,
      arcType: Cesium.ArcType.NONE,
      vertexFormat: Cesium.PolylineMaterialAppearance.VERTEX_FORMAT,
    });
    return new Cesium.Primitive({
      geometryInstances: new Cesium.GeometryInstance({ geometry }),
      appearance: solidAppearance(color),
      depthFailAppearance: solidAppearance(failColor),
      asynchronous: false,
    });
  }

  function replaceCollection(old) {
    const scene = requireViewer().scene;
    if (old) scene.primitives.remove(old); // destroys the collection and its primitives
    const fresh = new Cesium.PrimitiveCollection();
    scene.primitives.add(fresh);
    return fresh;
  }

  function addRemainingTrack() {
    const style = state.cfg.style;
    const width = style.trackWidthPx * 0.8 * state.cfg.scale;
    state.remaining = replaceCollection(state.remaining);
    for (const seg of state.track.segments) {
      const positions = state.track.positions.slice(seg.start, seg.end + 1);
      state.remaining.add(makeLine(positions, width, rgba(style.restColor), rgba(style.restColor, FAIL_ALPHA)));
    }
  }

  function createMarker() {
    const viewer = requireViewer();
    const style = state.cfg.style;
    const size = style.markerSizePx * state.cfg.scale;
    const accent = rgba(style.accentColor);
    const points = new Cesium.PointPrimitiveCollection();
    const never = Number.POSITIVE_INFINITY;
    state.halo = points.add({
      pixelSize: size * 2.2,
      color: rgba(style.accentColor, HALO_ALPHA),
      disableDepthTestDistance: never,
    });
    state.core = points.add({
      pixelSize: size,
      color: accent,
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 3,
      disableDepthTestDistance: never,
    });
    if (state.markerCollection) viewer.scene.primitives.remove(state.markerCollection);
    viewer.scene.primitives.add(points);
    state.markerCollection = points;
  }

  async function loadScene(scene) {
    requireViewer();
    state.track = buildTrack(scene.track);
    state.travelledKey = null;
    if (state.cfg.style.showRemaining) addRemainingTrack();
    else state.remaining = replaceCollection(state.remaining);
    createMarker();
    setPhotoPins([]); // photo pins arrive with WP-17
    return { ok: true, vertices: state.track.positions.length };
  }

  function updateTravelled(index, marker) {
    const key = [index, marker.lon, marker.lat, marker.h].join("|");
    if (key === state.travelledKey) return;
    state.travelledKey = key;
    const style = state.cfg.style;
    const width = style.trackWidthPx * state.cfg.scale;
    const accent = rgba(style.accentColor);
    const failColor = rgba(style.accentColor, TRAVELLED_FAIL_ALPHA);
    const markerPos = Cesium.Cartesian3.fromDegrees(marker.lon, marker.lat, marker.h);
    state.travelled = replaceCollection(state.travelled);
    for (const seg of state.track.segments) {
      if (seg.start > index) break;
      const end = Math.min(seg.end, index);
      const positions = state.track.positions.slice(seg.start, end + 1);
      if (end === index) {
        const last = positions[positions.length - 1];
        if (!Cesium.Cartesian3.equals(last, markerPos)) positions.push(markerPos);
      }
      if (positions.length >= 2) state.travelled.add(makeLine(positions, width, accent, failColor));
    }
  }

  function setMarker(marker) {
    const pos = Cesium.Cartesian3.fromDegrees(marker.lon, marker.lat, marker.h);
    if (state.halo) state.halo.position = pos;
    if (state.core) state.core.position = pos;
  }

  function setProgress(progressIndex, marker) {
    requireViewer();
    updateTravelled(progressIndex, marker);
    setMarker(marker);
  }

  function setPhotoPins(visiblePhotos) {
    // WP-17 adds photo pins here; WP-06 draws none.
    void visiblePhotos;
  }

  // ------------------------------------------------------------------ frame loop
  function setCamera(c) {
    const viewer = requireViewer();
    viewer.camera.frustum.fov = Cesium.Math.toRadians(c.fov);
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(c.lon, c.lat, c.h),
      orientation: {
        heading: Cesium.Math.toRadians(c.heading),
        pitch: Cesium.Math.toRadians(c.pitch),
        roll: Cesium.Math.toRadians(c.roll || 0),
      },
    });
  }

  function setTime(utc) {
    if (!utc) return;
    requireViewer().clock.currentTime = Cesium.JulianDate.fromIso8601(utc);
  }

  function isLoaded() {
    const globe = requireViewer().scene.globe;
    const globeReady = !globe || !globe.show || globe.tilesLoaded;
    const tilesetReady = !state.tileset || state.tileset.tilesLoaded;
    return globeReady && tilesetReady;
  }

  async function renderFrame(f, o) {
    const viewer = requireViewer();
    const t0 = performance.now();
    setCamera(f.camera);
    setProgress(f.progressIndex, f.marker);
    setTime(f.utc);
    setPhotoPins(f.visiblePhotos || []);
    let stable = 0;
    let iterations = 0;
    for (;;) {
      viewer.render();
      iterations++;
      stable = isLoaded() ? stable + 1 : 0;
      if (stable >= o.stableIterations || performance.now() - t0 > o.timeoutMs) break;
      await sleep(stable > 0 ? 0 : 15); // let tile requests complete
    }
    updateDataCredits();
    return {
      ok: true,
      iterations,
      tilesLoaded: stable >= o.stableIterations,
      ms: performance.now() - t0,
    };
  }

  // ------------------------------------------------------------------ credits (03 §8)
  // Keeps lines with letters or digits only: drops separators such as the middle dot between logos.
  function textLines(text) {
    return text
      .split("\n")
      .map((s) => s.trim())
      .filter((line) => /[\p{L}\p{N}]/u.test(line));
  }

  // On-screen credits: the text of the container plus the alt/title of its logos.
  function screenCreditLines() {
    const container = document.querySelector(".cesium-widget-credits");
    if (!container) return [];
    const lines = textLines(container.innerText);
    for (const img of container.querySelectorAll("img")) {
      const label = (img.alt || img.title || "").trim();
      if (label) lines.push(label);
    }
    return lines.filter((line) => !UI_LABELS.has(line));
  }

  // Data-attribution list (the collapsed popup); Cesium refills it on every frame, even while hidden.
  function attributionListLines() {
    const list = document.querySelector(".cesium-credit-lightbox ul");
    if (!list) return [];
    return Array.from(list.children)
      .map((el) => el.textContent.replace(/\s+/g, " ").trim())
      .filter((line) => /[\p{L}\p{N}]/u.test(line) && !UI_LABELS.has(line));
  }

  function unique(lines) {
    const seen = new Set();
    return lines.filter((line) => {
      if (seen.has(line)) return false;
      seen.add(line);
      return true;
    });
  }

  // Cesium can briefly list no data providers for a new viewport; remembering what was seen keeps them on screen.
  function rememberAttribution() {
    state.seenAttribution = unique([...state.seenAttribution, ...attributionListLines()]);
    return state.seenAttribution;
  }

  function updateDataCredits() {
    const box = document.getElementById("dataCredits");
    if (!box) return;
    const shown = new Set(screenCreditLines());
    const extra = rememberAttribution().filter((line) => !shown.has(line));
    box.textContent = extra.join("\n");
    box.style.display = extra.length > 0 ? "block" : "none";
    const container = document.querySelector(".cesium-widget-credits");
    const containerHeight = container ? container.offsetHeight : 0;
    box.style.bottom = 8 + containerHeight + 4 + "px";
  }

  function credits() {
    return unique([...screenCreditLines(), ...rememberAttribution()]);
  }

  // ------------------------------------------------------------------ public API
  window.gpxfly = { init, sampleHeights, loadScene, renderFrame, credits };
  window.gpxflyReady = true;
})();
