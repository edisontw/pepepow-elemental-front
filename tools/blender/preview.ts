import * as pc from 'playcanvas';
import { UnitAnimationController } from '../../src/rendering/unit-animation-controller';

const canvas = document.querySelector<HTMLCanvasElement>('#view')!;
const status = document.querySelector<HTMLOutputElement>('#status')!;
const clip = document.querySelector<HTMLSelectElement>('#clip')!;
try {
  const app = new pc.Application(canvas, { graphicsDeviceOptions: { antialias: true, alpha: false } });
  app.graphicsDevice.maxPixelRatio = Math.min(window.devicePixelRatio, 1.5);
  app.setCanvasResolution(pc.RESOLUTION_AUTO);
  const resize = () => app.resizeCanvas(canvas.clientWidth, canvas.clientHeight);
  window.addEventListener('resize', resize); resize();
  app.scene.ambientLight = new pc.Color(.42, .45, .48);
  const camera = new pc.Entity('Review camera');
  camera.addComponent('camera', { clearColor: new pc.Color(.075, .10, .12), projection: pc.PROJECTION_ORTHOGRAPHIC, orthoHeight: 1.6 });
  camera.setPosition(3, 4, 5); camera.lookAt(0, .9, 0); app.root.addChild(camera);
  const light = new pc.Entity('Key');
  light.addComponent('light', { type: 'directional', color: new pc.Color(1, .93, .81), intensity: 1.6, castShadows: false });
  light.setEulerAngles(45, 30, 0); app.root.addChild(light);
  const floor = new pc.Entity('Floor');
  const floorMat = new pc.StandardMaterial(); floorMat.diffuse = new pc.Color(.16,.20,.21); floorMat.update();
  floor.addComponent('render',{type:'plane',material:floorMat}); floor.setLocalScale(60,1,60); floor.setPosition(0,-.015,0); app.root.addChild(floor);
  const asset = new pc.Asset('unit.vanguard', 'container', { url: '/media/unit-production/vanguard/skinned-candidate.glb' });
  app.assets.add(asset);
  let models: pc.Entity[] = [];
  let controllers: UnitAnimationController[] = [];
  let crowd = false; let rts = false; let enemy = false; let trigger = true; let tick = 0;
  let teamMaterial: pc.StandardMaterial | undefined;
  const tint = () => {
    if (!teamMaterial) return;
    teamMaterial.diffuse = enemy ? new pc.Color(.78,.16,.12) : new pc.Color(.10,.62,.48);
    teamMaterial.update();
  };
  const frameCamera = () => {
    camera.camera!.orthoHeight = crowd ? 15 : rts ? 5.5 : 1.6;
    camera.setPosition(crowd ? 12 : 3, crowd ? 18 : 4, crowd ? 20 : 5);
    camera.lookAt(0, crowd ? 0 : .9, 0);
  };
  const create = () => {
    controllers.forEach(c => c.destroy()); models.forEach(m => m.destroy());
    models = []; controllers = [];
    const resource = asset.resource as pc.ContainerResource;
    for (let i=0;i<(crowd?100:1);i++) {
      const model = resource.instantiateRenderEntity(); app.root.addChild(model);
      model.setPosition(crowd ? (i%10-4.5)*2.2 : 0, 0, crowd ? (Math.floor(i/10)-4.5)*2.2 : 0);
      for (const render of model.findComponents('render') as pc.RenderComponent[]) {
        render.castShadows = false;
        for (const mesh of render.meshInstances) {
          if (mesh.material.name !== 'TEAM') continue;
          teamMaterial ??= (mesh.material as pc.StandardMaterial).clone();
          mesh.material = teamMaterial;
        }
      }
      models.push(model); controllers.push(new UnitAnimationController(app));
    }
    tint(); frameCamera(); trigger = true;
  };
  asset.once('load', create);
  asset.once('error', (error: unknown) => { status.textContent = `Asset load failed: ${String(error)}`; });
  app.assets.load(asset);
  document.querySelector('#crowd')!.addEventListener('click', (event) => {
    crowd = !crowd; (event.target as HTMLButtonElement).textContent = crowd ? 'Show one unit' : 'Show 100 units'; create();
  });
  document.querySelector('#zoom')!.addEventListener('click', () => { rts = !rts; frameCamera(); });
  document.querySelector('#team')!.addEventListener('click', () => { enemy = !enemy; tint(); });
  document.querySelector('#replay')!.addEventListener('click', create);
  clip.addEventListener('change', create);
  let elapsed = 0; let frames = 0;
  app.on('update', (dt: number) => {
    tick++;
    controllers.forEach((c,i) => c.sync('unit.vanguard', models[i]!, {
      tick, moving: clip.value === 'Move', frozen: false,
      attack: trigger && clip.value === 'Attack', cast: false,
      hit: trigger && clip.value === 'Hit', dead: clip.value === 'Death',
    }));
    trigger = false; elapsed += dt; frames++;
    if (elapsed >= 1 && models.length) {
      status.textContent = `${models.length} skinned units · ${Math.round(frames/elapsed)} FPS · ${controllers[0]?.state} · WebGL ready`;
      elapsed=0; frames=0;
    }
  });
  window.addEventListener('pagehide', () => {
    controllers.forEach(c=>c.destroy()); models.forEach(m=>m.destroy());
    teamMaterial?.destroy(); floorMat.destroy(); app.destroy();
  }, {once:true});
  app.start();
} catch (error) {
  status.textContent = `WebGL review unavailable: ${String(error)}`;
}
