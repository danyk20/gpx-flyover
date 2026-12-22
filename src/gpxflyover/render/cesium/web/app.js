// gpxflyover CesiumJS renderer, core (WP-06). Plain script, no build step.
// Contract: docs/plan/03-cesium-js-api.md §3-§8. Angles in degrees and heights in metres (renderer frame)
// cross the boundary; this file converts them to radians where Cesium needs it.
"use strict";
(function () {
  const SWISSTOPO_TERRAIN = "https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/";
  const SWISSTOPO_IMAGERY =
    "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg";
  const SWISSTOPO_RECTANGLE = [5.9, 45.8, 10.6, 47.9]; // tiles outside Switzerland return HTTP 400 (G0)
  const SWISSTOPO_GROUND_LEVEL = 18; // swisstopo terrain samples for google3d; providers.SWISSTOPO_SAMPLE_LEVEL
  const SWISSTOPO_BASE_COLOR = "#3a4236";
  const TILESET_TIMEOUT_MS = 60000;
  const SAMPLE_TIMEOUT_MS = 120000;
  const PUMP_INTERVAL_MS = 50;
  const CAMERA_SHIFT_TOLERANCE_M = 0.01; // renderFrame: the camera must end where setCamera put it
  const CAMERA_TURN_TOLERANCE_RAD = 1e-6;
  const FAIL_ALPHA = 0.35; // remaining track seen through terrain
  const TRAVELLED_FAIL_ALPHA = 0.5; // travelled track seen through trees and ridges
  const HALO_ALPHA = 0.35;
  const UI_LABELS = new Set(["Data attribution"]);
  const RELIEF_SOFT = { lambert: 3.5, ambient: 0.45 }; // default sun relief: flat sunlit ground keeps its photographed light
  const RELIEF_FULL = { lambert: 0.9, ambient: 0.3 }; // Cesium's defaults, lighting.terrainShading (much darker at low sun)
  const SHADOW_DARKNESS = 0.8; // Cesium: light left in cast shadows (higher = lighter shadows); G3 brightness check
  const SHADOW_MAP_SIZE = 4096;
  const SHADOW_MAX_DISTANCE_M = 10000.0;
  const PIN_SIZE_PX = 48; // at 1080 px short side; x scale
  const PIN_ENLARGED = 1.6; // active photo
  const PIN_LIFT_M = 25; // pin centre above the track point
  const PIN_POLE_TOP_M = 18;
  const LABEL_LIFT_M = 60; // label above the track point
  const LABEL_POLE_TOP_M = 58;
  const POLE_WIDTH_PX = 1.5; // x scale
  const POLE_ALPHA = 0.6;

  const state = {
    viewer: null,
    tileset: null,
    provider: null,
    cfg: null,
    terrain: null,
    groundTerrains: {}, // bare-ground models by source ("swisstopo", "world"), created on first use
    swisstopoCredited: false, // "© swisstopo" added to the screen credits for swisstopo ground heights
    track: { positions: [], segments: [] },
    remaining: null, // PrimitiveCollection with the remaining track
    travelled: null, // PrimitiveCollection with the travelled track
    travelledKey: null,
    markerCollection: null,
    halo: null,
    core: null,
    seenAttribution: [], // every data-attribution line seen on this page; never dropped (provider terms)
    colors: null, // per-vertex [r, g, b, a] bytes of the travelled track, or null (solid accent)
    labels: null, // LabelCollection of place labels (WP-17)
    labelPoles: null, // PolylineCollection with the label poles
    pins: null, // BillboardCollection of photo pins (WP-17); billboard.id = photo id
    pinPoles: null, // PolylineCollection with the pin poles
    creditScale: 1,
    coarseParentFilter: false, // the 3D Tiles traversal drops coarse parents of out-of-view children (google3d)
    coarseFilterOn: true, // tests switch the filter off to show what it prevents
    coarseTilesDropped: 0, // tiles the filter dropped in the latest traversal of state.tileset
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
    // The camera is scripted. Collision detection still runs on every render and lifts the camera above any surface
    // it finds at its position; while Google tiles load, that can be a coarse tile above the camera (it moved a
    // first frame 152 m up in the middle of its wait loop).
    viewer.scene.screenSpaceCameraController.enableCollisionDetection = false;
    viewer.scene.postProcessStages.fxaa.enabled = cfg.quality.fxaa;
    const globe = viewer.scene.globe;
    if (!globe) return;
    globe.depthTestAgainstTerrain = true;
    globe.maximumScreenSpaceError = cfg.quality.globeSse;
    globe.tileCacheSize = cfg.quality.tileCacheSize;
    globe.preloadSiblings = true;
    if (cfg.provider === "swisstopo") globe.baseColor = Cesium.Color.fromCssColorString(SWISSTOPO_BASE_COLOR);
  }

  // Sun and shadows (03 §7, G3). Terrain that casts shadows is always Lambert-shaded by Cesium with the globe's
  // lambertDiffuseMultiplier and vertexShadowDarkness, even with enableLighting off. Mean grey of the WP-17 test frame
  // at 2026-12-18T09:00Z (sun about 12 deg high; unlit 76.5): Cesium's defaults 36.6, plus cast shadows 26.4 (darkness
  // 0.6); RELIEF_SOFT 72.9, plus cast shadows 60.7 (darkness 0.8). Below the Eiger north face at 12:00Z (unlit 78.0):
  // 66.9 and 63.1. Without cast shadows (RECEIVE_ONLY) the default sun left the terrain unchanged.
  function applyLighting(lighting) {
    const viewer = requireViewer();
    const globe = viewer.scene.globe; // undefined for google3d (globe: false); viewer.terrainShadows would throw
    if (!lighting.enable) {
      viewer.shadows = false;
      if (globe) globe.enableLighting = false;
      return;
    }
    const atmosphere = viewer.scene.atmosphere;
    if (atmosphere && "dynamicLighting" in atmosphere) {
      atmosphere.dynamicLighting = Cesium.DynamicAtmosphereLightingType.SUNLIGHT;
    }
    if (!globe) {
      viewer.shadows = false; // google3d: the photogrammetry already holds its light and shadows; only the sky follows the sun
      return;
    }
    const relief = lighting.terrainShading ? RELIEF_FULL : RELIEF_SOFT;
    globe.enableLighting = true;
    globe.lambertDiffuseMultiplier = relief.lambert;
    globe.vertexShadowDarkness = relief.ambient;
    viewer.shadows = lighting.shadows;
    if (!lighting.shadows) return;
    viewer.terrainShadows = Cesium.ShadowMode.ENABLED; // mountains cast shadows into valleys at a low sun
    const shadowMap = viewer.scene.shadowMap;
    shadowMap.softShadows = true;
    shadowMap.size = SHADOW_MAP_SIZE;
    shadowMap.darkness = SHADOW_DARKNESS;
    shadowMap.maximumDistance = SHADOW_MAX_DISTANCE_M;
  }

  // Credits scale with the frame and wrap inside the attribution zone (03 §8).
  function applyCreditLayout(width, height) {
    const scale = Math.min(width, height) / 1080;
    const f = width > 1.2 * height ? 0.41 : 1.0;
    const root = document.documentElement.style;
    root.setProperty("--credit-scale", String(scale));
    root.setProperty("--credit-max-width", (f * width) / scale - 20 + "px");
    state.creditScale = scale;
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
    installCoarseParentFilter();
  }

  // ------------------------------------------------------------------ 3D Tiles: coarse parents
  // With REPLACE refinement, CesiumJS draws a tile whose screen-space error is still too large when none of its
  // children is in view (it has nothing to refine into). Google Photorealistic 3D Tiles have coarse parents whose
  // geometry reaches outside their children's bounding volumes. With the camera inside such a parent's box, that
  // low-detail mesh is drawn above the real surface of a neighbouring branch: a flat single-colour area that hides
  // the terrain, the track and the labels (G5 demo frames 1363-1370). The tiles that do cover that ground are
  // selected as well, so leaving such parents out of the selection leaves no hole.
  function isCoarseParent(tile, maximumError) {
    if (tile.refine !== Cesium.Cesium3DTileRefine.REPLACE) return false;
    const children = tile.children;
    if (children.length === 0 || !(tile._screenSpaceError > maximumError)) return false;
    // Cesium refreshed the children's visibility in this traversal: it visits them before deciding not to refine.
    for (let i = 0; i < children.length; i++) {
      if (children[i]._visible) return false; // a parent waiting for visible children stays as the placeholder
    }
    return true;
  }

  function dropCoarseParents(tileset) {
    const selected = tileset._selectedTiles;
    const maximumError = tileset.memoryAdjustedScreenSpaceError;
    let kept = 0;
    for (let i = 0; i < selected.length; i++) {
      if (!isCoarseParent(selected[i], maximumError)) selected[kept++] = selected[i];
    }
    const dropped = selected.length - kept;
    selected.length = kept;
    return dropped;
  }

  // Wraps the base traversal (the one Cesium uses unless skipLevelOfDetail is set) once per page; only
  // state.tileset is filtered. Returns false when this Cesium build lacks the internals (Python warns).
  function installCoarseParentFilter() {
    if (state.coarseParentFilter) return true;
    const traversal = Cesium.Cesium3DTilesetBaseTraversal;
    if (!traversal || typeof traversal.selectTiles !== "function" || !Cesium.Cesium3DTileRefine) return false;
    const selectTiles = traversal.selectTiles;
    traversal.selectTiles = function (tileset, frameState) {
      const ready = selectTiles.call(this, tileset, frameState);
      if (tileset === state.tileset && state.coarseFilterOn && Array.isArray(tileset._selectedTiles)) {
        state.coarseTilesDropped = dropCoarseParents(tileset);
      }
      return ready;
    };
    state.coarseParentFilter = true;
    return true;
  }

  // Test hook: replace the scene with the 3D tileset at url and no globe, as google3d has.
  async function loadTestTileset(url, filterOn) {
    const viewer = requireViewer();
    if (viewer.scene.globe) viewer.scene.globe.show = false;
    if (state.tileset) viewer.scene.primitives.remove(state.tileset);
    const tileset = await Cesium.Cesium3DTileset.fromUrl(url);
    viewer.scene.primitives.add(tileset);
    tileset.maximumScreenSpaceError = state.cfg.quality.tilesetSse;
    state.tileset = tileset;
    state.coarseFilterOn = filterOn !== false;
    return { ok: true, coarseParentFilter: installCoarseParentFilter() };
  }

  async function init(cfg) {
    state.cfg = cfg;
    state.provider = cfg.provider;
    if (cfg.ionToken) Cesium.Ion.defaultAccessToken = cfg.ionToken;
    const setup = await setupProvider(cfg);
    state.terrain = setup.terrain;
    state.viewer = new Cesium.Viewer("cesiumContainer", viewerOptions(cfg, setup));
    configureViewer(state.viewer, cfg);
    applyLighting(cfg.lighting);
    applyCreditLayout(cfg.width, cfg.height);
    if (cfg.provider === "google3d") await addGoogleTileset(cfg);
    return {
      ok: true,
      cesiumVersion: Cesium.VERSION,
      webgl: webglInfo(state.viewer),
      provider: cfg.provider,
      coarseParentFilter: cfg.provider === "google3d" ? state.coarseParentFilter : null,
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

  // Bare-ground models for google3d, whose photo mesh holds tree crowns and roofs (03 §3). "swisstopo":
  // swissALTI3D through swisstopo's terrain service (Switzerland, about mean sea level); "world": Cesium World
  // Terrain through ion (ellipsoidal; null without an ion token). Each is created on first use; Python lines the
  // heights up with the mesh.
  async function groundTerrain(source) {
    if (!state.groundTerrains[source]) {
      if (source === "swisstopo") {
        state.groundTerrains[source] = await withTimeout(
          Cesium.CesiumTerrainProvider.fromUrl(SWISSTOPO_TERRAIN),
          TILESET_TIMEOUT_MS,
          "swisstopoTerrain",
        );
      } else if (source === "world") {
        if (!state.cfg.ionToken) return null;
        state.groundTerrains[source] = await withTimeout(
          Cesium.createWorldTerrainAsync(),
          TILESET_TIMEOUT_MS,
          "worldTerrain",
        );
      } else {
        throw new Error("unknown ground source " + source);
      }
    }
    return state.groundTerrains[source];
  }

  async function sampleGroundHeights(points, source) {
    requireViewer();
    const terrain = await groundTerrain(source);
    if (!terrain) return null;
    const carts = points.map(([lon, lat]) => Cesium.Cartographic.fromDegrees(lon, lat));
    const sampling =
      source === "swisstopo"
        ? Cesium.sampleTerrain(terrain, SWISSTOPO_GROUND_LEVEL, carts)
        : Cesium.sampleTerrainMostDetailed(terrain, carts);
    const heights = (await withTimeout(sampling, SAMPLE_TIMEOUT_MS, "sampleGroundHeights")).map(heightOrNull);
    if (source === "swisstopo" && !state.swisstopoCredited && heights.some((h) => h !== null)) {
      // the track's heights come from swisstopo data: credit it on screen as the swisstopo provider does
      state.viewer.creditDisplay.addStaticCredit(new Cesium.Credit("\u00a9 swisstopo", true));
      state.swisstopoCredited = true;
    }
    return heights;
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

  // Per-vertex colours at TRAVELLED_FAIL_ALPHA: hidden parts of a coloured line (under tree crowns, behind a ridge)
  // keep their colours. Cesium's PolylineColorAppearance shader with the alpha scaled.
  const FADED_COLOR_FS =
    "in vec4 v_color;\n" +
    "void main() {\n" +
    "  vec4 color = czm_gammaCorrect(v_color);\n" +
    "  out_FragColor = vec4(color.rgb, color.a * " + TRAVELLED_FAIL_ALPHA.toFixed(3) + ");\n" +
    "}\n";

  function fadedColorAppearance() {
    return new Cesium.PolylineColorAppearance({ translucent: true, fragmentShaderSource: FADED_COLOR_FS });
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

  // Travelled line with one colour per vertex (WP-17 colour-by), fainter where hidden. Same vertex format for both.
  function makeColorLine(positions, colors, width) {
    const geometry = new Cesium.PolylineGeometry({
      positions,
      width,
      colors,
      colorsPerVertex: true,
      arcType: Cesium.ArcType.NONE,
      vertexFormat: Cesium.PolylineMaterialAppearance.VERTEX_FORMAT,
    });
    return new Cesium.Primitive({
      geometryInstances: new Cesium.GeometryInstance({ geometry }),
      appearance: new Cesium.PolylineColorAppearance(),
      depthFailAppearance: fadedColorAppearance(),
      asynchronous: false,
    });
  }

  function byteColor(c) {
    return Cesium.Color.fromBytes(c[0], c[1], c[2], c[3]);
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

  function removeCollection(key) {
    if (!state[key]) return;
    requireViewer().scene.primitives.remove(state[key]); // destroys the collection and its primitives
    state[key] = null;
  }

  // Place labels: text, pole from the ground to the label (03 §7). Heights are in the renderer frame.
  function labelText(label) {
    const isPeak = label.kind === "peak" || label.kind === "saddle";
    if (!isPeak) return label.name;
    return "\u25B2 " + label.name + (label.ele != null ? " " + label.ele + " m" : "");
  }

  function buildLabels(labels) {
    const scene = requireViewer().scene;
    const scale = state.cfg.scale;
    removeCollection("labels");
    removeCollection("labelPoles");
    state.labels = new Cesium.LabelCollection();
    state.labelPoles = new Cesium.PolylineCollection();
    scene.primitives.add(state.labels);
    scene.primitives.add(state.labelPoles);
    const poleMaterial = Cesium.Material.fromType("Color", {
      color: Cesium.Color.WHITE.withAlpha(POLE_ALPHA),
    });
    for (const label of labels) {
      state.labels.add({
        id: label.id,
        position: Cesium.Cartesian3.fromDegrees(label.lon, label.lat, label.h + LABEL_LIFT_M),
        text: labelText(label),
        font: '600 ' + Math.round(26 * scale) + 'px "Helvetica Neue", Helvetica, Arial, sans-serif',
        style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        fillColor: Cesium.Color.WHITE,
        outlineColor: Cesium.Color.BLACK.withAlpha(0.75),
        outlineWidth: 4,
        horizontalOrigin: Cesium.HorizontalOrigin.CENTER,
        verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
        distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 15000),
        scaleByDistance: new Cesium.NearFarScalar(1000, 1.0, 15000, 0.55),
        translucencyByDistance: new Cesium.NearFarScalar(10000, 1.0, 15000, 0.0),
      });
      state.labelPoles.add({
        positions: [
          Cesium.Cartesian3.fromDegrees(label.lon, label.lat, label.h),
          Cesium.Cartesian3.fromDegrees(label.lon, label.lat, label.h + LABEL_POLE_TOP_M),
        ],
        width: POLE_WIDTH_PX * scale,
        material: poleMaterial,
      });
    }
  }

  function decodeImage(src) {
    const img = new Image();
    img.src = src;
    return img.decode().catch(() => null); // a broken thumbnail leaves an empty pin; the frame still renders
  }

  // Photo pins: round thumbnails on poles (03 §7). Images are decoded before they are added, so a pin never shows late.
  async function buildPhotoPins(photos) {
    const scene = requireViewer().scene;
    const scale = state.cfg.scale;
    await Promise.all(photos.map((p) => decodeImage(p.thumb)));
    removeCollection("pins");
    removeCollection("pinPoles");
    state.pins = new Cesium.BillboardCollection();
    state.pinPoles = new Cesium.PolylineCollection();
    scene.primitives.add(state.pins);
    scene.primitives.add(state.pinPoles);
    const poleMaterial = Cesium.Material.fromType("Color", {
      color: Cesium.Color.WHITE.withAlpha(POLE_ALPHA),
    });
    const size = PIN_SIZE_PX * scale;
    for (const p of photos) {
      state.pins.add({
        id: p.id,
        position: Cesium.Cartesian3.fromDegrees(p.lon, p.lat, p.h + PIN_LIFT_M),
        image: p.thumb,
        width: size,
        height: size,
        verticalOrigin: Cesium.VerticalOrigin.CENTER,
        disableDepthTestDistance: 5000,
      });
      state.pinPoles.add({
        positions: [
          Cesium.Cartesian3.fromDegrees(p.lon, p.lat, p.h),
          Cesium.Cartesian3.fromDegrees(p.lon, p.lat, p.h + PIN_POLE_TOP_M),
        ],
        width: POLE_WIDTH_PX * scale,
        material: poleMaterial,
      });
    }
  }

  function pinsReady() {
    if (!state.pins) return true;
    for (let i = 0; i < state.pins.length; i++) {
      if (state.pins.get(i).ready === false) return false;
    }
    return true;
  }

  async function loadScene(scene) {
    requireViewer();
    state.track = buildTrack(scene.track);
    state.colors = scene.track.colors || null;
    state.travelledKey = null;
    if (state.cfg.style.showRemaining) addRemainingTrack();
    else state.remaining = replaceCollection(state.remaining);
    createMarker();
    buildLabels(scene.labels || []);
    await buildPhotoPins(scene.photos || []);
    setPhotoPins([]);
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
      const colors = state.colors ? state.colors.slice(seg.start, end + 1).map(byteColor) : null;
      if (end === index) {
        const last = positions[positions.length - 1];
        if (!Cesium.Cartesian3.equals(last, markerPos)) {
          positions.push(markerPos);
          if (colors) colors.push(byteColor(state.colors[index])); // the marker takes the colour of progressIndex
        }
      }
      if (positions.length < 2) continue;
      if (colors) state.travelled.add(makeColorLine(positions, colors, width));
      else state.travelled.add(makeLine(positions, width, accent, failColor));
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

  // Every pin is always shown; the active photo (visiblePhotos) is enlarged.
  function setPhotoPins(visiblePhotos) {
    if (!state.pins) return;
    const base = PIN_SIZE_PX * state.cfg.scale;
    for (let i = 0; i < state.pins.length; i++) {
      const pin = state.pins.get(i);
      const size = visiblePhotos.includes(pin.id) ? base * PIN_ENLARGED : base;
      pin.width = size;
      pin.height = size;
    }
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

  function cameraPose(camera) {
    return { position: Cesium.Cartesian3.clone(camera.positionWC), direction: Cesium.Cartesian3.clone(camera.directionWC) };
  }

  // Nothing may move the camera between setCamera and the screenshot; a frame that moved is rendered again.
  function cameraMovedFrom(pose, camera) {
    const shift = Cesium.Cartesian3.distance(pose.position, camera.positionWC);
    const turn = Cesium.Cartesian3.angleBetween(pose.direction, camera.directionWC);
    return shift > CAMERA_SHIFT_TOLERANCE_M || turn > CAMERA_TURN_TOLERANCE_RAD;
  }

  function setTime(utc) {
    if (!utc) return;
    requireViewer().clock.currentTime = Cesium.JulianDate.fromIso8601(utc);
  }

  function isLoaded() {
    const globe = requireViewer().scene.globe;
    const globeReady = !globe || !globe.show || globe.tilesLoaded;
    const tilesetReady = !state.tileset || state.tileset.tilesLoaded;
    return globeReady && tilesetReady && pinsReady();
  }

  async function renderFrame(f, o) {
    const viewer = requireViewer();
    const t0 = performance.now();
    setCamera(f.camera);
    const pose = cameraPose(viewer.camera);
    setProgress(f.progressIndex, f.marker);
    setTime(f.utc);
    setPhotoPins(f.visiblePhotos || []);
    state.coarseTilesDropped = 0;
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
      cameraMoved: cameraMovedFrom(pose, viewer.camera),
      coarseTilesDropped: state.coarseTilesDropped,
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
    // Both blocks are zoomed by --credit-scale, so offsets are given in unzoomed px (screen px / scale).
    const container = document.querySelector(".cesium-widget-credits");
    const containerHeight = container ? container.getBoundingClientRect().height / state.creditScale : 0;
    box.style.bottom = 8 + containerHeight + 4 + "px";
  }

  function credits() {
    return unique([...screenCreditLines(), ...rememberAttribution()]);
  }

  // ------------------------------------------------------------------ public API
  // Test-only: the lighting settings in effect (names of the Cesium enums), so tests need no pixels.
  function lightingState() {
    const viewer = requireViewer();
    const globe = viewer.scene.globe;
    const shadowName = globe
      ? Object.keys(Cesium.ShadowMode).find((k) => Cesium.ShadowMode[k] === globe.shadows)
      : undefined;
    return {
      shadows: viewer.shadows,
      terrainShadows: shadowName || null,
      enableLighting: globe ? globe.enableLighting : false,
      lambert: globe ? globe.lambertDiffuseMultiplier : null,
      ambient: globe ? globe.vertexShadowDarkness : null,
      darkness: viewer.scene.shadowMap ? viewer.scene.shadowMap.darkness : null,
    };
  }

  window.gpxfly = {
    init,
    sampleHeights,
    sampleGroundHeights,
    loadScene,
    renderFrame,
    credits,
    _lightingState: lightingState,
    _loadTestTileset: loadTestTileset,
  };
  window.gpxflyReady = true;
})();
