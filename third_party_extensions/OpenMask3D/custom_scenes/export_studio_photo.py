"""Reproject retained RGB photographs onto instance45 instead of fused vertex colors."""
import argparse
import json
import zipfile

import numpy as np
import open3d as o3d
from PIL import Image
from scipy import ndimage
import trimesh

from .complete_instance import DESTINATION, SCENE, VIEWS
from .export_studio_texture_full import sample

FOLDER = DESTINATION / 'studio_photo_v4'


def prepare():
    FOLDER.mkdir(exist_ok=True)
    mesh = o3d.io.read_triangle_mesh(str(DESTINATION / 'instance45_completed_mesh.ply'))
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    center = vertices[faces].mean(1)
    mesh.compute_vertex_normals()
    normal = np.asarray(mesh.vertex_normals)[faces].mean(1)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-15)
    manifest = json.loads((SCENE / 'manifest.json').read_text())
    intrinsic = np.asarray(manifest['intrinsic'])[:3, :3]
    ray_scene = o3d.t.geometry.RaycastingScene()
    tensor_mesh = o3d.t.geometry.TriangleMesh.from_legacy(mesh)
    ray_scene.add_triangles(tensor_mesh)
    best, chosen = np.zeros(len(faces)), np.full(len(faces), -1, dtype=int)
    photo_xy = np.zeros((len(faces), 3, 2), dtype=np.float32)
    back_position = np.loadtxt(SCENE / 'pose/16.txt')[:3, 3]
    back_direction = back_position - center
    back_direction /= np.linalg.norm(back_direction, axis=1, keepdims=True)
    back_cosine = (normal * back_direction).sum(1)
    for view in VIEWS:
        pose = np.loadtxt(SCENE / 'pose' / f'{view}.txt')
        inverse = np.linalg.inv(pose)
        camera = vertices @ inverse[:3, :3].T + inverse[:3, 3]
        projected = camera @ intrinsic.T
        xy = projected[:, :2] / projected[:, 2:3]
        centers = center @ inverse[:3, :3].T + inverse[:3, 3]
        q = centers @ intrinsic.T
        pixel = np.rint(q[:, :2] / q[:, 2:3]).astype(int)
        depth = np.asarray(Image.open(SCENE / 'depth' / f'{view}.png'), dtype=float) / manifest['depth_scale']
        foreground = ndimage.binary_dilation(np.asarray(Image.open(DESTINATION / f'sam_{view:02d}.png')) > 0, iterations=1)
        h, w = depth.shape
        valid_vertex = (camera[:, 2] > .01) & (xy[:, 0] >= 1) & (xy[:, 0] < w - 2) & (xy[:, 1] >= 1) & (xy[:, 1] < h - 2)
        valid = np.all(valid_vertex[faces], axis=1)
        safe = pixel.copy(); safe[:, 0] = np.clip(safe[:, 0], 0, w-1); safe[:, 1] = np.clip(safe[:, 1], 0, h-1)
        sensor = depth[safe[:, 1], safe[:, 0]]
        direction = pose[:3, 3] - center
        distance = np.linalg.norm(direction, axis=1)
        cosine = (normal * (direction / distance[:, None])).sum(1)
        valid &= (cosine > .12) & ((sensor <= 0) | (np.abs(sensor - centers[:, 2]) < .04))
        valid &= foreground[safe[:, 1], safe[:, 0]]
        # Check vertex foreground too so texture triangles cannot cross onto the carpet.
        p = np.rint(xy).astype(int)
        p[:, 0] = np.clip(p[:, 0], 0, w-1); p[:, 1] = np.clip(p[:, 1], 0, h-1)
        valid &= np.all(foreground[p[:, 1], p[:, 0]][faces], axis=1)
        candidates = np.flatnonzero(valid)
        ray = np.c_[np.repeat(pose[None, :3, 3], len(candidates), axis=0), center[candidates] - pose[:3, 3]]
        hit = ray_scene.cast_rays(o3d.core.Tensor(ray.astype(np.float32)))['t_hit'].numpy()
        valid[candidates] &= np.abs(hit - 1) * distance[candidates] < .0015
        score = cosine ** 4 / np.maximum(distance ** 2, .001)
        # Use one sharp front image coherently across both eyes and the eye mask.
        if view == 16: score = np.where(cosine > .3, 1e5 + cosine, score)
        if view == 31: score = np.where((cosine > .3) & (cosine >= back_cosine), 1e6 + cosine, score)
        update = valid & (score > best)
        best[update], chosen[update] = score[update], view
        photo_xy[update] = xy[faces[update]]
        print('View', view, 'visible faces', int(valid.sum()), 'updated', int(update.sum()), flush=True)
    np.savez_compressed(FOLDER / 'photo_projection.npz', chosen_view=chosen, photo_xy=photo_xy)
    print('Photo-covered faces:', int((chosen >= 0).sum()), '/', len(faces), flush=True)


def render(mesh, face_colors, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    manifest = json.loads((SCENE / 'manifest.json').read_text())
    k = np.asarray(manifest['intrinsic'])[:3, :3]
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    fig, axes = plt.subplots(2, 3, figsize=(15, 10))
    for row, view in enumerate([31, 16]):
        inv = np.linalg.inv(np.loadtxt(SCENE / 'pose' / f'{view}.txt'))
        cam = v @ inv[:3, :3].T + inv[:3, 3]
        q = cam @ k.T; xy = q[:, :2] / q[:, 2:3]
        order = np.argsort(-cam[f, 2].mean(1))
        lower, upper = xy.min(0), xy.max(0); mid = (lower + upper)/2; span = max(upper-lower)*1.12
        image = np.asarray(Image.open(SCENE / 'color' / f'{view}.jpg'))
        axes[row, 0].imshow(image)
        for column, colors in [(1, np.asarray(mesh.vertex_colors)[f].mean(1)), (2, face_colors)]:
            axes[row, column].add_collection(PolyCollection(xy[f][order], facecolors=colors[order], edgecolors='none', linewidths=0, rasterized=True))
        for column, title in enumerate(['Retained RGB photograph', 'Previous fused PLY colors', 'Photo reprojection (actual PNG)']):
            ax=axes[row,column]; ax.set_xlim(mid[0]-span/2,mid[0]+span/2);ax.set_ylim(mid[1]+span/2,mid[1]-span/2)
            ax.set_aspect('equal');ax.set_xticks([]);ax.set_yticks([]);ax.set_title(title,fontsize=12);ax.set_facecolor('#f5f6f7')
    fig.suptitle('Instance45 | check against the source photographs',fontsize=17)
    fig.subplots_adjust(left=.02,right=.985,top=.9,bottom=.035,wspace=.04,hspace=.15)
    fig.savefig(output,dpi=140,facecolor='white');plt.close(fig)


def export():
    mesh = o3d.io.read_triangle_mesh(str(DESTINATION / 'instance45_completed_mesh.ply'))
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    data = np.load(FOLDER / 'photo_projection.npz'); chosen, xy = data['chosen_view'], data['photo_xy']
    missing = np.flatnonzero(chosen < 0)
    width = 4096; height = 4096 if 1152 + ((len(missing)+511)//512)*8 <= 4096 else 8192
    atlas = np.full((height,width,3),255,np.uint8);uv=np.zeros((len(f),3,2))
    for index, view in enumerate(VIEWS):
        image=np.asarray(Image.open(SCENE/'color'/f'{view}.jpg').convert('RGB'))
        ox,oy=index%3*640,index//3*360;atlas[oy:oy+360,ox:ox+640]=image
        select=chosen==view
        uv[select,:,0]=(xy[select,:,0]+ox+.5)/width
        uv[select,:,1]=1-(xy[select,:,1]+oy+.5)/height
    # Only unobserved surfaces use the previous color estimate, explicitly recorded.
    xx,yy=np.meshgrid(np.arange(8),np.arange(8));w1=(xx.ravel()-1)/5;w2=(yy.ravel()-1)/5
    weights=np.c_[1-w1-w2,w1,w2]
    for start in range(0,len(missing),4096):
        ids=missing[start:start+4096];ordinal=np.arange(start,start+len(ids));x=ordinal%512*8;y=1152+ordinal//512*8
        rgb=np.asarray(mesh.vertex_colors)[f[ids]]*255
        tile=np.rint(np.clip(np.einsum('pc,nck->npk',weights,rgb),0,255)).astype(np.uint8).reshape(-1,8,8,3)
        atlas[y[:,None,None]+np.arange(8)[None,:,None],x[:,None,None]+np.arange(8)[None,None,:]]=tile
        for corner,(dx,dy) in enumerate([(1.5,1.5),(6.5,1.5),(1.5,6.5)]):
            uv[ids,corner,0]=(x+dx)/width;uv[ids,corner,1]=1-(y+dy)/height
    texture=FOLDER/'jackjack45_photo_v4.png';Image.fromarray(atlas).save(texture)
    mtl=FOLDER/'jackjack45_photo_v4.mtl';mtl.write_text('newmtl PhotoTexture\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nNs 0\nd 1\nillum 2\n'+f'map_Kd {texture.name}\n')
    t=json.loads((DESTINATION/'stl_export_report.json').read_text());positions=v*1000+np.asarray(t['translation_mm'])
    obj=FOLDER/'jackjack45_photo_v4.obj'
    with obj.open('w') as stream:
        stream.write(f'mtllib {mtl.name}\no JackJack45\n')
        np.savetxt(stream,positions,fmt='v %.16f %.16f %.16f');np.savetxt(stream,np.asarray(mesh.vertex_normals),fmt='vn %.16f %.16f %.16f')
        np.savetxt(stream,uv.reshape(-1,2),fmt='vt %.10f %.10f');stream.write('usemtl PhotoTexture\n')
        for index,(a,b,c) in enumerate(f+1):
            first=index*3+1;stream.write(f'f {a}/{first}/{a} {b}/{first+1}/{b} {c}/{first+2}/{c}\n')
    loaded=trimesh.load(str(obj),force='mesh',process=False)
    image=np.asarray(loaded.visual.material.image.convert('RGB'))
    sampled=sample(image,loaded.visual.uv[loaded.faces].mean(1))/255
    assert len(loaded.faces)==len(f) and np.isfinite(sampled).all()
    photo_errors=[]
    for view in VIEWS:
        select=chosen==view
        pixels=xy[select].mean(1)
        source=np.asarray(Image.open(SCENE/'color'/f'{view}.jpg').convert('RGB'))
        source_uv=np.c_[(pixels[:,0]+.5)/source.shape[1],1-(pixels[:,1]+.5)/source.shape[0]]
        photo_errors.append(np.abs(sample(source,source_uv)-sampled[select]*255))
    error=np.concatenate(photo_errors)
    assert error.max()<.05
    check=trimesh.Trimesh(vertices=np.asarray(loaded.vertices),faces=np.asarray(loaded.faces),process=False);check.merge_vertices();assert check.is_volume
    render(mesh,sampled,FOLDER/'photo_vs_old_vs_new.png')
    report={'texture_source':'Retained 640x360 camera RGB photographs, not fused vertex colors','triangles':len(f),'photo_faces':int((chosen>=0).sum()),
            'estimated_unseen_faces':len(missing),'front_view':31,'single_front_photo_used_across_eye_region':True,'geometry_unchanged':True,'watertight':bool(check.is_watertight),
            'view_face_counts':{str(view):int((chosen==view).sum()) for view in VIEWS},'studio_tested':False}
    report['camera_photo_sampling_error_rgb255_max']=float(error.max())
    (FOLDER/'validation.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
    (FOLDER/'README.txt').write_text('V4：直接使用保留的多视角 RGB 照片重投影，脸部优先使用第31视角，恢复眼罩与蓝色眼睛。\n'
        'OBJ、MTL、PNG 放在一起，Studio重新导入 jackjack45_photo_v4.obj，Color选Texture。\n'
        'photo_vs_old_vs_new.png 对比源照片、旧PLY颜色、重新读取的照片贴图。\n不可见底面沿用原有估计颜色；几何不变；Studio兼容仍未实测。\n',encoding='utf-8')
    archive=DESTINATION/'instance45_studio_photo_v4.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for name in ['jackjack45_photo_v4.obj','jackjack45_photo_v4.mtl','jackjack45_photo_v4.png','photo_vs_old_vs_new.png','validation.json','README.txt']:z.write(FOLDER/name,arcname=name)
    print('Archive:',archive,'bytes:',archive.stat().st_size,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--stage',choices=['project','export'],required=True);args=parser.parse_args()
    prepare() if args.stage=='project' else export()
