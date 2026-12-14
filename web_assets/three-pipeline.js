import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {PLYLoader} from 'three/addons/loaders/PLYLoader.js';
import {LDrawLoader} from 'three/addons/loaders/LDrawLoader.js';
import {LDrawConditionalLineMaterial} from 'three/addons/materials/LDrawConditionalLineMaterial.js';

const $=id=>document.getElementById(id), gltf=new GLTFLoader(), ply=new PLYLoader();
const states={idle:'就绪',starting:'正在启动',running:'处理中',prepared:'几何已准备',stage_complete:'阶段已完成',preview:'历史结果',skipped:'未执行',complete:'执行完成',partial:'部分结果',failed:'失败',cancelled:'已停止',interrupted:'已中断',pending:'等待'};
let bootstrap, state={}, flow=localStorage.getItem('threeFlow')||'stl', source='demo', selected='', signature='', sourceSignature='', poll=null;
let legoQueue = Promise.resolve();
let refreshId = 0, loadingExample = false, starting = false, uploading = false;
let stageSignature = '';
const stageButtons = [...document.querySelectorAll('#threeStageControls [data-run-stage]')];
const versionRows = [...document.querySelectorAll('#threeStageControls [data-three-version]')];

export async function request(path,body){const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw new Error(data.error||'请求失败');return data;}
export async function uploadFile(path, file, fields) {
    if (file.size > 128 * 1024 ** 2) throw new Error('文件超过 128 MiB');
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = '';
    for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return request(path, {...fields, name: file.name, data: btoa(binary)});
}
function message(text,error=false){const box=$('threeNotice');box.replaceChildren();if(text){const n=document.createElement('div');n.className='notice '+(error?'error':'warning');n.textContent=text;box.append(n);}}
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function baseName(value){return String(value||'').replaceAll('\\','/').split('/').pop();}
function setMode(mode) {
    const modes = {image: ['imageWorkflow', 'mode2dButton'], '3d': ['threeWorkflow', 'mode3dButton'],
        scene: ['sceneWorkflow', 'modeSceneButton'], ar: ['arucoWorkflow', 'modeArButton']};
    if ($('arch-tab-building')) modes.architecture = ['arch-workspace', 'arch-tab-building'];
    if (!Object.hasOwn(modes, mode)) mode = 'image';
    window.uiMode = mode;
    localStorage.setItem('pipelineMode', mode);
    const url = new URL(location.href);
    if (url.hash === '#architecture') url.hash = '';
    url.searchParams.set('mode', mode);
    if (url.href !== location.href) history.replaceState(history.state, '', url);
    for (const [key, [panel, button]] of Object.entries(modes)) {
        $(panel).hidden = key !== mode;
        $(button).classList.toggle('active', key === mode);
        if (key === mode) $(button).setAttribute('aria-current', 'page');
        else $(button).removeAttribute('aria-current');
    }
    document.querySelector('.assistant-launch').hidden = mode !== 'image';
    if (mode !== 'image') {
        document.querySelector('.assistant-panel').hidden = true;
        document.body.classList.remove('assistant-open');
    }
    if (mode === '3d') {
        sourceView?.resize();
        resultView?.resize();
        refresh();
    } else if (mode === 'image') window.refresh?.();
    window.dispatchEvent(new CustomEvent('pipeline-mode-change', {detail: {mode}}));
}
window.setPipelineMode=setMode;
$('modeSceneButton').addEventListener('click',()=>setMode('scene'));
$('arch-tab-building')?.addEventListener('click',()=>setMode('architecture'));
$('mode3dButton').addEventListener('click',()=>setMode('3d'));$('mode2dButton').addEventListener('click',()=>setMode('image'));

export class Viewport{
 constructor(element){this.el=element;this.serial=0;this.model=null;this.renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});this.renderer.setPixelRatio(Math.min(devicePixelRatio,2));this.renderer.setClearColor(0xf1efe7,1);this.renderer.outputColorSpace=THREE.SRGBColorSpace;element.append(this.renderer.domElement);this.scene=new THREE.Scene();this.camera=new THREE.PerspectiveCamera(38,1,.01,100000);this.camera.position.set(3,2,3);this.controls=new OrbitControls(this.camera,this.renderer.domElement);this.controls.enableDamping=true;this.dirty=true;this.controls.addEventListener('change',()=>{this.dirty=true;});this.scene.add(new THREE.HemisphereLight(0xffffff,0xa3a99a,2));const key=new THREE.DirectionalLight(0xffffff,2);key.position.set(4,8,5);this.scene.add(key);this.ro=new ResizeObserver(()=>this.resize());this.ro.observe(element);this.animate=()=>{this.frame=requestAnimationFrame(this.animate);if(!this.el.getBoundingClientRect().width)return;this.controls.update();if(this.dirty){this.dirty=false;try{this.renderer.render(this.scene,this.camera);}catch(error){this.text('显示失败：'+error.message.slice(0,160));}}};this.animate();}
 resize(){const w=this.el.clientWidth,h=this.el.clientHeight;if(!w||!h)return;this.renderer.setSize(w,h,false);this.camera.aspect=w/h;this.camera.updateProjectionMatrix();this.dirty=true;}
 text(text){let n=this.el.querySelector('.three-placeholder');if(!n){n=node('div',text,'three-placeholder');this.el.append(n);}n.textContent=text;n.hidden=!text;}
 clear(cancel=true){if(cancel)this.serial++;if(this.model){this.scene.remove(this.model);this.model.traverse(p=>{p.geometry?.dispose();for(const m of [p.material].flat().filter(Boolean)){for(const t of Object.values(m))if(t?.isTexture)t.dispose();m.dispose();}});this.model=null;}if(this.grid){this.scene.remove(this.grid);this.grid.geometry.dispose();this.grid.material.dispose();this.grid=null;}this.dirty=true;}
 async load(asset){const serial=++this.serial;this.clear(false);this.text('正在加载 '+asset.label+'…');try{let model;if(asset.kind==='mesh'){model=(await gltf.loadAsync(asset.url)).scene;}else if(asset.kind==='points'){const geometry=await ply.loadAsync(asset.url);/* PLY double positions must become Float32 for WebGL. */geometry.setAttribute('position',new THREE.Float32BufferAttribute(geometry.attributes.position.array,3));geometry.rotateX(-Math.PI/2);model=new THREE.Points(geometry,new THREE.PointsMaterial({color:geometry.hasAttribute('color')?0xffffff:0x727d67,vertexColors:geometry.hasAttribute('color'),size:2,sizeAttenuation:false}));}else if(asset.kind==='voxel'){const data=await request(asset.url);model=new THREE.Group();const cube=new THREE.BoxGeometry(...data.size);const material=new THREE.MeshStandardMaterial({roughness:.9});const instances=new THREE.InstancedMesh(cube,material,data.centers.length);const transform=new THREE.Object3D();data.centers.forEach((c,i)=>{transform.position.set(...c);transform.updateMatrix();instances.setMatrixAt(i,transform.matrix);instances.setColorAt(i,new THREE.Color().setRGB(...data.colors[i].map(v=>v/255),THREE.SRGBColorSpace));});model.add(instances);model.rotation.x=-Math.PI/2;}else if(asset.kind==='lego'){const load=async()=>{const loader=new LDrawLoader();loader.setPartsLibraryPath('/ldraw/');loader.setConditionalLineMaterial(LDrawConditionalLineMaterial);loader.smoothNormals=false;await loader.preloadMaterials('/ldraw/LDConfig.ldr');return await loader.loadAsync(asset.url);};const task=legoQueue.then(load);legoQueue=task.catch(()=>{});model=await task;model.rotation.x=Math.PI;model.traverse(p=>{if(p.isLineSegments)p.visible=false;});}if(serial!==this.serial)return;this.model=model;this.scene.add(model);const box=new THREE.Box3().setFromObject(model);if(box.isEmpty())throw new Error('没有可显示的几何');const size=box.getSize(new THREE.Vector3()),center=box.getCenter(new THREE.Vector3()),span=Math.max(size.x,size.y,size.z,1e-5);this.camera.near=span/1000;this.camera.far=span*100;this.camera.position.copy(center).add(new THREE.Vector3(span*1.25,span*.8,span*1.45));this.controls.target.copy(center);this.camera.updateProjectionMatrix();this.controls.update();this.grid=new THREE.GridHelper(span*1.6,12,0xc8c5b8,0xdedbce);this.grid.position.set(center.x,box.min.y-.01*span,center.z);this.scene.add(this.grid);this.text('');this.resize();}catch(error){if(serial===this.serial)this.text('预览失败：'+error.message);throw error;}}
}
let sourceView,resultView;
try{sourceView=new Viewport($('threeSourceView'));resultView=new Viewport($('threeResultView'));window.__threeViews={source:sourceView,result:resultView};}catch(error){message('浏览器需要启用 WebGL：'+error.message,true);}

function options() {
    const values = {
        source_unit_mm: Number($('threeUnit').value),
        source_up_axis: $('threeAxis').value,
        target_width_studs: Number($('threeStuds').value),
    };
    if (flow !== 'stl') {
        values.poisson_depth = Number($('threeDepth').value);
        values.density_quantile = Number($('threeDensity').value);
    }
    if (flow === 'ply_color') {
        const exposure = $('threeExposure').value;
        values.palette_exposure_stops = exposure === '' ? null : Number(exposure);
    } else {
        values.color = Number($('threeColor').value);
    }
    return values;
}
function updateColorSwatch() {
    $('threeColorSwatch').style.backgroundColor = $('threeColor').selectedOptions[0]?.dataset.swatch || '#a0a5a9';
}

function applyOptions(values) {
    const fields = {source_unit_mm: 'threeUnit', source_up_axis: 'threeAxis', target_width_studs: 'threeStuds',
        poisson_depth: 'threeDepth', density_quantile: 'threeDensity', palette_exposure_stops: 'threeExposure'};
    for (const [key, id] of Object.entries(fields)) {
        if (values[key] !== undefined) $(id).value = values[key] ?? '';
    }
    if (values.color !== undefined) {
        const select = $('threeColor');
        select.querySelector('[data-history-color]')?.remove();
        if (![...select.options].some(option => option.value === String(values.color))) {
            const option = new Option('历史配色', values.color);
            option.dataset.historyColor = '';
            select.add(option);
        }
        select.value = values.color;
    }
    updateColorSwatch();
}
function flowDefaults() {
    const meta = bootstrap.flows.find(entry => entry.id === flow);
    return {source_unit_mm: meta.unit, source_up_axis: meta.axis, target_width_studs: 12,
        poisson_depth: 7, density_quantile: .005, palette_exposure_stops: null, color: 4};
}

function configFlow() {
    const meta = bootstrap.flows.find(entry => entry.id === flow);
    $('threeFlow').value = flow;
    $('threeFile').accept = flow === 'stl' ? '.stl' : '.ply';
    $('threeReconstruction').hidden = flow === 'stl';
    $('threeTextureExposure').hidden = flow !== 'ply_color';
    $('threeMonoColor').hidden = flow === 'ply_color';
    $('threeAxis').querySelector('[value="auto"]').disabled = flow !== 'stl';
    $('threeSourceFileName').value = meta.available ? meta.demo : '';
    $('threeSourceName').hidden = true;
    stageButtons[0].textContent = flow === 'stl' ? '整理 Mesh' : '重建 Mesh';
    for (const element of $('threeStageControls').querySelectorAll('[data-three-texture]')) {
        element.hidden = flow !== 'ply_color';
    }
    applyOptions(flowDefaults());
}
function configureExamples() {
    const examples = bootstrap.examples || [];
    const list = $('threeExamples');
    list.replaceChildren();
    for (const example of examples) {
        const option = node('option', example.label);
        option.value = example.id;
        list.append(option);
    }
    $('threeExamplesRow').hidden = !examples.length && !bootstrap.flows.find(entry => entry.id === flow).available;
    list.hidden = !examples.length;
    $('threeDemo').textContent = examples.length ? '载入示例' : '载入默认示例';
    const match = examples.find(example => example.flow === flow);
    if (match) list.value = match.id;

}
function showSelectedSource(selection = state) {
    if (!selection.source) return;
    source = selection.source;
    const name = baseName(selection.source_origin || source);
    $('threeSourceFileName').value = name === 'original.ply' && selection.example?.id === 'rhino16' ? 'rhino.ply' : name;
    $('threeSourceName').textContent = selection.example?.description || '';
    $('threeSourceName').hidden = !$('threeSourceName').textContent;
    if (selection.example) {
        $('threeExamples').value = selection.example.id;
    }
}
function isLayoutPreview(status) {
    return status.layout_only || status.report?.legolization?.mode === 'layout-preview';
}

export function updateGuide(link, status, title) {
    const model = status.assets?.find(asset => ['lego', 'lego_ldr'].includes(asset.id)
        && /\.(mpd|ldr)$/i.test(asset.path));
    link.hidden = !model || isLayoutPreview(status);
    if (link.hidden) {
        link.removeAttribute('href');
    } else {
        link.href = '/lego?' + new URLSearchParams({path: model.path, label: title, view: 'instructions'});
    }
}
async function showAsset(asset) {
    if (!asset || !resultView) return;
    selected = asset.id;
    for (const button of $('threeAssets').querySelectorAll('button')) {
        button.classList.toggle('active', button.dataset.asset === selected);
    }
    $('threeResultTitle').textContent = asset.label;
    const image = asset.kind === 'image';
    $('threeTextureImage').hidden = !image;
    $('threeResultView').hidden = image;
    if (image) {
        resultView.clear();
        $('threeAtlas').src = asset.url;
        return;
    }
    try {
        await resultView.load(asset);
    } catch (error) {
        if (selected === asset.id) message(error.message, true);
    }
}
function canPreview(asset, status) {
    return asset.id !== 'source' && !(asset.id === 'lego' && isLayoutPreview(status))
        && ['mesh', 'points', 'voxel', 'lego', 'image'].includes(asset.kind);
}

function matchesInput() {
    return state.flow === flow && (source === 'demo' || state.source === source);
}

function renderAssets() {
    const assets = matchesInput() ? state.assets || [] : [];
    const nextSignature = JSON.stringify(assets.map(asset => [asset.id, asset.path]));
    if (signature !== nextSignature) {
        signature = nextSignature;
        const previews = assets.filter(asset => canPreview(asset, state));
        $('threeAssets').replaceChildren(...previews.map(asset => {
            const button = node('button', asset.label);
            button.type = 'button';
            button.dataset.asset = asset.id;
            button.onclick = () => showAsset(asset);
            return button;
        }));
        $('threeDownloads').replaceChildren(...assets.map(asset => {
            const label = asset.id === 'lego' && isLayoutPreview(state) ? '历史 LDraw 文件' : asset.label;
            const link = node('a', label);
            link.href = asset.url;
            link.download = baseName(asset.path);
            return link;
        }));
        const current = previews.find(asset => asset.id === selected);
        const preferred = ['lego', 'lego_candidate', 'texture', 'mesh', 'voxel']
            .map(id => previews.find(asset => asset.id === id)).find(Boolean);
        const stageResult = previews.find(asset => asset.id === state.target_stage);
        const target = state.running ? preferred : stageResult || current || preferred;
        if (target) showAsset(target);
    }
    const original = assets.find(asset => asset.id === 'source');
    if (original && sourceSignature !== original.path) {
        sourceSignature = original.path;
        $('threeInputKind').textContent = original.kind === 'points' ? '· 点云' : '· Mesh';
        sourceView?.load(original).catch(error => message(error.message, true));
    }
}
function renderStages(locked) {
    if (!bootstrap) return;
    const match = matchesInput();
    const current = options();
    const geometryKeys = ['source_unit_mm', 'source_up_axis', ...(flow === 'stl' ? [] : ['poisson_depth', 'density_quantile'])];
    const geometryMatches = match && geometryKeys.every(key => current[key] === state.options?.[key]);
    const progress = [{label: '输入', done: match && state.stages?.some(stage => stage.id === 'source' && stage.status === 'complete')}];
    let prerequisiteReady = true;
    let activeStage = state.stages?.find(stage => stage.status === 'running')?.id || state.target_stage;
    if (activeStage === 'voxel') activeStage = 'lego';
    progress[0].running = Boolean(match && state.running && activeStage === 'source');
    for (const button of stageButtons.filter(element => !element.hidden)) {
        const id = button.dataset.runStage;
        const result = match && (id !== 'lego' || !isLayoutPreview(state)) ? state.stages?.find(stage => stage.id === id) : undefined;
        const hasModel = id === 'lego' && match && !isLayoutPreview(state) && state.assets?.some(asset => asset.id === 'lego');
        const done = Boolean(geometryMatches && (result?.status === 'complete' || hasModel));
        const running = Boolean(match && state.running && activeStage === id);
        const failed = result?.status === 'failed';
        button.disabled = locked || !prerequisiteReady;
        button.title = prerequisiteReady ? '' : '请先完成前一步';
        progress.push({label: {mesh: 'Mesh', texture: '贴图', lego: 'LEGO'}[id], done, running, failed});
        prerequisiteReady = done;
    }
    const currentIndex = progress.some(stage => stage.running)
        ? progress.findIndex(stage => stage.running) : progress.findIndex(stage => !stage.done);
    const signature = JSON.stringify([progress, currentIndex]);
    if (signature === stageSignature) return;
    stageSignature = signature;
    $('threeStages').replaceChildren(...progress.map((stage, index) => {
        const appearance = stage.failed ? 'failed' : stage.running || index === currentIndex ? 'wait' : stage.done ? 'active' : '';
        const chip = node('div', stage.label, 'step ' + appearance);
        chip.title = stage.failed ? '运行失败' : stage.running ? '运行中' : stage.done ? '已完成' : '待运行';
        if (index === currentIndex) chip.setAttribute('aria-current', 'step');
        return chip;
    }));
}

function versionLabel(row) {
    if (row.example?.label) return row.example.label;
    const time = row.started ? new Date(row.started * 1000).toLocaleString('zh-CN', {hour12: false}) : '';
    return [row.source, time].filter(Boolean).join(' · ') || baseName(row.output);
}

function fillVersionList(select, rows, currentValue) {
    const entries = rows.map(row => [row.output, versionLabel(row)]);
    const key = JSON.stringify(entries);
    if (select.dataset.versions === key) return;
    const old = select.value;
    select.dataset.versions = key;
    select.replaceChildren(new Option(rows.length ? '选择历史版本' : '暂无历史版本', ''),
        ...entries.map(([value, label]) => new Option(label, value)));
    const values = new Set(entries.map(([value]) => value));
    select.value = values.has(old) ? old : values.has(currentValue) ? currentValue : '';
}

function renderVersions(locked) {
    const history = state.flow === flow ? state.history || [] : [];
    for (const row of versionRows) {
        const id = row.dataset.threeVersion;
        const select = row.querySelector('select');
        const byAsset = new Map();
        for (const record of history) {
            const asset = record.stage_versions?.[id];
            if (asset && (!byAsset.has(asset) || record.target_stage === id)) byAsset.set(asset, record);
        }
        const rows = [...byAsset.values()];
        const activeAsset = matchesInput() && state.assets?.find(asset => asset.id === id)?.path;
        fillVersionList(select, rows, byAsset.get(activeAsset)?.output);
        select.disabled = locked || !rows.length;
        row.querySelector('button').disabled = locked || !select.value;
    }
    const records = $('threeHistory');
    fillVersionList(records, history, state.output);
    records.disabled = locked || !history.length;
    $('threeLoadHistory').disabled = locked || !records.value;
}

async function refresh() {
    if (!bootstrap || window.uiMode !== '3d') return;
    const id = ++refreshId;
    try {
        const requestedFlow = flow;
        const nextState = await request('/api/3d/status?flow=' + requestedFlow);
        if (id !== refreshId || requestedFlow !== flow) return;
        state = nextState;
        window.threePipelineState = state;
        updateControls();
        const activeResult = matchesInput();
        const status = activeResult && state.output ? states[state.status] || state.status : '尚未运行';
        $('threeBadge').textContent = status;
        $('badge').textContent = '3D · ' + (status === '尚未运行' ? '就绪' : status);
        $('threeElapsed').textContent = (activeResult ? state.elapsed || 0 : 0) + ' 秒';
        const detail = activeResult ? state.example?.label || state.message || '' : '';
        $('threeStatus').textContent = detail;
        $('threeStatus').title = activeResult ? state.output || '' : '';
        $('threeStatus').hidden = !detail || detail === status || ['failed', 'cancelled', 'interrupted'].includes(state.status);
        const log = $('threeLog');
        const logText = (activeResult && state.logs) || '等待任务……';
        if (log.textContent !== logText) {
            const nearEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
            log.textContent = logText;
            if (nearEnd) log.scrollTop = log.scrollHeight;
        }
        renderAssets();
        updateGuide($('threeGuide'), activeResult ? state : {}, state.example?.label || baseName(state.source) || 'LEGO 模型');
        if (activeResult && ['failed','interrupted','cancelled'].includes(state.status)) message(state.message, state.status === 'failed');
    } catch (error) {
        if (id === refreshId) message(error.message, true);
    } finally {
        if (id === refreshId) {
            clearTimeout(poll);
            poll = setTimeout(refresh, 1200);
        }
    }
}
function updateControls() {
    const locked = Boolean(state.busy || starting || uploading || loadingExample);
    for (const id of ['threeDemo', 'threeChoose', 'threeFlow', 'threeExamples']) {
        $(id).disabled = locked;
    }
    $('threeStop').disabled = !state.running;
    $('threeStop').textContent = state.target_stage === 'lego' ? '停止求解' : '停止当前阶段';
    renderStages(locked);
    renderVersions(locked);
}

async function start(targetStage) {
    if (starting || state.busy || uploading || loadingExample) return;
    const fields = ['threeStuds', 'threeUnit', ...(flow === 'stl' ? [] : ['threeDepth', 'threeDensity']),
        ...(flow === 'ply_color' ? ['threeExposure'] : [])];
    for (const id of fields) {
        if ($(id).validity.valid) continue;
        if (id !== 'threeStuds') $('threeSettings').open = true;
        $(id).reportValidity();
        return;
    }
    starting = true;
    updateControls();
    try {
        message('');
        selected = signature = sourceSignature = '';
        $('threeGuide').hidden = true;
        sourceView?.clear();
        resultView?.clear();
        sourceView?.text('正在读取原文件…');
        resultView?.text('等待阶段产物…');
        await request('/api/3d/start', {workflow: '3d', flow, source, options: options(), target_stage: targetStage,
            continue_from: matchesInput() ? state.output : undefined});
        await refresh();
    } catch (error) {
        message(error.message, true);
    } finally {
        starting = false;
        updateControls();
    }
}
async function changeFlow() {
    flow = $('threeFlow').value;
    localStorage.setItem('threeFlow', flow);
    source = 'demo';
    selected = signature = sourceSignature = '';
    $('threeGuide').hidden = true;
    sourceView?.clear();
    resultView?.clear();
    $('threeResultTitle').textContent = '阶段产物';
    $('threeInputKind').textContent = '';
    $('threeTextureImage').hidden = true;
    $('threeResultView').hidden = false;
    sourceView?.text('载入默认输入…');
    resultView?.text('选择阶段产物查看');
    configFlow();
    configureExamples();
    updateControls();
    message('');
    const requested = flow;
    await refresh();
    if (state.flow !== requested || flow !== requested) return;
    if (state.options) applyOptions(state.options);
    showSelectedSource();
    updateControls();
}
$('threeFlow').addEventListener('change', changeFlow);
$('threeColor').addEventListener('change', updateColorSwatch);
$('threeSettings').addEventListener('input', updateControls);
for (const button of stageButtons) button.onclick = () => start(button.dataset.runStage);
$('threeStop').onclick = async () => {
    try {
        await request('/api/3d/stop', {output: state.output});
        await refresh();
    } catch (error) {
        message(error.message, true);
    }
};
$('threeChoose').onclick = () => $('threeFile').click();
$('threeFile').addEventListener('change', async () => {
    const file = $('threeFile').files[0];
    if (!file || uploading) return;
    uploading = true;
    updateControls();
    try {
        message('正在上传 ' + file.name);
        const result = await uploadFile('/api/3d/upload', file, {flow});
        source = result.path;
        selected = signature = sourceSignature = '';
        configFlow();
        $('threeSourceFileName').value = file.name;
        $('threeGuide').hidden = true;
        $('threeTextureImage').hidden = true;
        $('threeResultView').hidden = false;
        sourceView?.clear();
        resultView?.clear();
        sourceView?.text('运行 Mesh 阶段后查看');
        resultView?.text('等待阶段产物…');
        $('threeResultTitle').textContent = '阶段产物';
        $('threeInputKind').textContent = '';
        renderAssets();
        message('');
    } catch (error) {
        message(error.message, true);
    } finally {
        $('threeFile').value = '';
        uploading = false;
        updateControls();
    }
});
$('threeDemo').onclick = async () => {
    loadingExample = true;
    updateControls();
    try {
        message('');
        const exampleId = $('threeExamples').value;
        const result = await request('/api/3d/demo', {flow, example_id: exampleId});
        flow = result.flow || flow;
        localStorage.setItem('threeFlow', flow);
        source = 'demo';
        configFlow();
        if (result.options) applyOptions(result.options);
        showSelectedSource(result);
        selected = signature = sourceSignature = '';
        await refresh();
    } catch (error) {
        message(error.message, true);
    } finally {
        loadingExample = false;
        updateControls();
    }
};
async function loadVersion(output, stage) {
    if (!output || loadingExample || state.busy) return;
    loadingExample = true;
    updateControls();
    try {
        message('');
        const result = await request('/api/3d/load', {flow, output});
        showSelectedSource(result);
        if (result.options) applyOptions(result.options);
        selected = signature = sourceSignature = '';
        await refresh();
        const preview = stage && result.assets?.find(asset => asset.id === stage && canPreview(asset, result));
        if (preview && selected !== preview.id) await showAsset(preview);
    } catch (error) {
        message(error.message, true);
    } finally {
        loadingExample = false;
        updateControls();
    }
}
$('threeHistory').onchange = updateControls;
$('threeLoadHistory').onclick = () => loadVersion($('threeHistory').value);
for (const row of versionRows) {
    const select = row.querySelector('select');
    select.onchange = updateControls;
    row.querySelector('button').onclick = () => loadVersion(select.value, row.dataset.threeVersion);
}
try {
    bootstrap = await request('/api/3d/bootstrap');
    if (!bootstrap.flows.some(item => item.id === flow)) flow = 'stl';
    configFlow();
    configureExamples();
    if (!bootstrap.core_available) message('请配置三维处理模块 LEGOLIZER_ROOT 与 PROCESSING3D_PYTHON', true);
    const requested = location.hash === '#architecture' ? 'architecture' : new URLSearchParams(location.search).get('mode');
    const defaultMode = document.body.dataset.defaultMode;
    const mode = window.uiMode || requested || (defaultMode === 'architecture' ? defaultMode : localStorage.getItem('pipelineMode'))
        || defaultMode || 'image';
    setMode(mode);
    updateControls();
    if (window.uiMode === '3d') {
        await refresh();
        if (state.options) applyOptions(state.options);
        showSelectedSource();
        updateControls();
    }
} catch (error) {
    message('3D 工作台初始化失败：' + error.message, true);
}
