// CesiumJS headless spike (WP-01). Throw-away code. Exposes window.spike.
// Angles in degrees at the boundary, heights in metres (renderer height frame).
"use strict";
(function () {
  const S = {
    cfg: null, viewer: null, provider: null, tileset: null, sampleLevel: null,
    halo: null, core: null, track: null,
  };

  const accent = () => Cesium.Color.fromBytes(255, 107, 53, 255);
  const white = () => Cesium.Color.WHITE;

  function creditLines() {
    const el = document.querySelector('.cesium-widget-credits');
    if (!el) return [];
    return el.innerText.split('\n').map((s) => s.trim()).filter(Boolean);
  }

  function webglInfo(viewer) {
    let gl = null;
    try { gl = viewer.scene.context._gl; } catch (e) { gl = null; }
    if (!gl) {
      const c = document.createElement('canvas');
      gl = c.getContext('webgl2') || c.getContext('webgl');
    }
    if (!gl) return { vendor: null, renderer: null, version: null };
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    return {
      vendor: gl.getParameter(ext ? ext.UNMASKED_VENDOR_WEBGL : gl.VENDOR),
      renderer: gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER),
      version: gl.getParameter(gl.VERSION),
      debugExtension: !!ext,
    };
  }

  async function init(cfg) {
    const t0 = performance.now();
    S.cfg = cfg;
    const p = cfg.provider;
    if (cfg.ionToken) Cesium.Ion.defaultAccessToken = cfg.ionToken;

    let terrainProvider = undefined;
    let baseLayer = false;
    if (p === 'cesium') {
      terrainProvider = await Cesium.createWorldTerrainAsync({ requestVertexNormals: true, requestWaterMask: true });
      baseLayer = Cesium.ImageryLayer.fromWorldImagery({ style: Cesium.IonWorldImageryStyle.AERIAL });
    } else if (p === 'swisstopo') {
      terrainProvider = await Cesium.CesiumTerrainProvider.fromUrl(
        'https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/', { requestVertexNormals: true });
      baseLayer = new Cesium.ImageryLayer(new Cesium.UrlTemplateImageryProvider({
        url: 'https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg',
        maximumLevel: 20, credit: '© swisstopo',
        rectangle: Cesium.Rectangle.fromDegrees(5.9, 45.8, 10.6, 47.9), // Swiss coverage only (avoids 400s)
      }));
    } else if (p === 'google3d') {
      if (cfg.googleKey) Cesium.GoogleMaps.defaultApiKey = cfg.googleKey;
    } else {
      throw new Error('unknown provider ' + p);
    }
    S.provider = terrainProvider || null;

    const opts = {
      baseLayer,
      animation: false, timeline: false, baseLayerPicker: false, geocoder: false, homeButton: false,
      sceneModePicker: false, navigationHelpButton: false, fullscreenButton: false, infoBox: false,
      selectionIndicator: false, projectionPicker: false,
      useDefaultRenderLoop: false, requestRenderMode: false, shouldAnimate: false,
      contextOptions: { webgl: { preserveDrawingBuffer: true, alpha: false } },
      msaaSamples: cfg.quality.msaa,
    };
    if (p === 'google3d') { opts.globe = false; opts.baseLayer = false; }
    else { opts.terrainProvider = terrainProvider; }

    const v = new Cesium.Viewer('cesiumContainer', opts);
    S.viewer = v;
    v.useBrowserRecommendedResolution = false;
    v.resolutionScale = cfg.scale;
    v.scene.screenSpaceCameraController.enableInputs = false;
    v.scene.postProcessStages.fxaa.enabled = cfg.quality.fxaa;
    if (v.scene.globe) {
      const g = v.scene.globe;
      g.depthTestAgainstTerrain = true;
      g.maximumScreenSpaceError = cfg.quality.globeSse;
      g.tileCacheSize = cfg.quality.tileCacheSize;
      g.preloadSiblings = true;
    }
    if (p === 'google3d') {
      // Working call form for 1.148.1: no arguments; key from GoogleMaps.defaultApiKey, else ion asset 2275207.
      S.tileset = await withTimeout(Cesium.createGooglePhotorealistic3DTileset(), 60000, 'createGooglePhotorealistic3DTileset');
      v.scene.primitives.add(S.tileset);
      S.tileset.maximumScreenSpaceError = cfg.quality.tilesetSse;
    }
    return {
      ok: true,
      cesiumVersion: Cesium.VERSION,
      webgl: webglInfo(v),
      provider: p,
      initMs: performance.now() - t0,
      msaaSamples: v.scene.msaaSamples,
      hasTerrain: !!(v.scene.globe && v.terrainProvider && v.terrainProvider !== undefined),
    };
  }

  function withTimeout(promise, ms, label) {
    let timer;
    const t = new Promise((_, rej) => { timer = setTimeout(() => rej(new Error(label + ' timed out after ' + ms + ' ms')), ms); });
    return Promise.race([promise, t]).finally(() => clearTimeout(timer));
  }

  function toCarts(points) {
    return points.map(([lon, lat]) => Cesium.Cartographic.fromDegrees(lon, lat));
  }

  // Probe which sampleTerrain level returns heights for the given points (swisstopo).
  async function probeLevels(points, levels) {
    const out = [];
    for (const L of levels) {
      try {
        const r = await Cesium.sampleTerrain(S.provider, L, toCarts(points));
        const heights = r.map((c) => (c && typeof c.height === 'number' ? c.height : null));
        out.push({ level: L, valid: heights.filter((h) => h !== null).length, total: points.length, heights });
      } catch (e) {
        out.push({ level: L, valid: 0, total: points.length, error: String(e) });
      }
    }
    return out;
  }

  function setSampleLevel(L) { S.sampleLevel = L; return { ok: true, level: L }; }

  async function sampleHeights(points) {
    const carts = toCarts(points);
    const p = S.cfg.provider;
    let res;
    if (p === 'google3d') {
      // Tiles only load while rendering; the default render loop is off, so pump render() during the sample.
      const pump = setInterval(() => S.viewer.render(), 50);
      try { res = await withTimeout(S.viewer.scene.sampleHeightMostDetailed(carts), 120000, 'sampleHeightMostDetailed'); }
      finally { clearInterval(pump); }
    }
    else if (p === 'swisstopo') res = await Cesium.sampleTerrain(S.provider, S.sampleLevel, carts);
    else res = await Cesium.sampleTerrainMostDetailed(S.provider, carts);
    return res.map((c) => (c && typeof c.height === 'number' && !Number.isNaN(c.height) ? c.height : null));
  }

  // Track line (one segment) + marker. track: {lon:[], lat:[], h:[]} with h = surface + 3 m.
  function initScene(track, marker, widthPx) {
    const v = S.viewer;
    const flat = [];
    for (let i = 0; i < track.lon.length; i++) flat.push(track.lon[i], track.lat[i], track.h[i]);
    const positions = Cesium.Cartesian3.fromDegreesArrayHeights(flat);
    const geom = new Cesium.PolylineGeometry({
      positions, width: widthPx, arcType: Cesium.ArcType.NONE,
      vertexFormat: Cesium.PolylineMaterialAppearance.VERTEX_FORMAT,
    });
    v.scene.primitives.add(new Cesium.Primitive({
      geometryInstances: new Cesium.GeometryInstance({ geometry: geom }),
      appearance: new Cesium.PolylineMaterialAppearance({
        material: Cesium.Material.fromType('Color', { color: accent() }),
      }),
      asynchronous: false,
    }));
    const pts = new Cesium.PointPrimitiveCollection();
    const pos = Cesium.Cartesian3.fromDegrees(marker.lon, marker.lat, marker.h);
    S.halo = pts.add({ position: pos, pixelSize: 16 * 2.2 * S.cfg.scale,
      color: Cesium.Color.fromBytes(255, 107, 53, 90), disableDepthTestDistance: Number.POSITIVE_INFINITY });
    S.core = pts.add({ position: pos, pixelSize: 16 * S.cfg.scale, color: accent(),
      outlineColor: white(), outlineWidth: 3, disableDepthTestDistance: Number.POSITIVE_INFINITY });
    v.scene.primitives.add(pts);
    return { ok: true, trackVertices: track.lon.length };
  }

  function setMarker(m) {
    const pos = Cesium.Cartesian3.fromDegrees(m.lon, m.lat, m.h);
    if (S.halo) S.halo.position = pos;
    if (S.core) S.core.position = pos;
  }

  function setCamera(c) {
    const v = S.viewer;
    v.camera.frustum.fov = Cesium.Math.toRadians(c.fov);
    v.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(c.lon, c.lat, c.h),
      orientation: {
        heading: Cesium.Math.toRadians(c.heading),
        pitch: Cesium.Math.toRadians(c.pitch),
        roll: Cesium.Math.toRadians(c.roll || 0),
      },
    });
  }

  function isLoaded() {
    const g = S.viewer.scene.globe;
    return (!g || !g.show || g.tilesLoaded) && (!S.tileset || S.tileset.tilesLoaded);
  }

  async function renderFrame(f, o) {
    const t0 = performance.now();
    const v = S.viewer;
    setCamera(f.camera);
    setMarker(f.marker);
    if (f.utc) v.clock.currentTime = Cesium.JulianDate.fromIso8601(f.utc);
    let stable = 0, it = 0;
    for (;;) {
      v.render();
      it++;
      stable = isLoaded() ? stable + 1 : 0;
      if (stable >= o.stableIterations || performance.now() - t0 > o.timeoutMs) break;
      await new Promise((r) => setTimeout(r, stable > 0 ? 0 : 15));
    }
    return { ok: true, iterations: it, tilesLoaded: stable >= o.stableIterations, ms: performance.now() - t0 };
  }

  // Sun + shadows (spike question 8). Time is an ISO string.
  function setLighting(timeIso) {
    const v = S.viewer;
    v.clock.shouldAnimate = false;
    v.clock.currentTime = Cesium.JulianDate.fromIso8601(timeIso);
    v.scene.globe.enableLighting = true;
    v.shadows = true;
    v.terrainShadows = Cesium.ShadowMode.ENABLED;
    v.scene.shadowMap.softShadows = true;
    v.scene.shadowMap.size = 4096;
    v.scene.shadowMap.darkness = 0.35;
    const atm = v.scene.atmosphere;
    const hasDyn = !!atm && 'dynamicLighting' in atm;
    if (hasDyn) atm.dynamicLighting = Cesium.DynamicAtmosphereLightingType.SUNLIGHT;
    return { ok: true, atmosphereDynamicLighting: hasDyn, shadowMapSize: v.scene.shadowMap.size };
  }

  // Full credit text incl. collapsed data-attribution popup (imagery credits live there).
  function creditsFull() {
    const el = document.querySelector('.cesium-credit-textContainer');
    if (!el) return [];
    return el.innerText.split('\n').map((s) => s.trim()).filter(Boolean);
  }

  window.spike = {
    init, probeLevels, setSampleLevel, sampleHeights, initScene, setMarker, setCamera,
    renderFrame, setLighting, credits: creditLines, creditsFull,
    viewer: () => S.viewer,
  };
})();
