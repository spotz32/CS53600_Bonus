"""Generate exposure/mirror or slight-rotation derivatives of one real session into <session>-augmentations/."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from gesture_app.augmentation import mirror_record, horizontal_mirror, brightness, slight_rotation
from gesture_app.data import recording_group
from gesture_app.landmarker import HandLandmarker


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--participant', default='p01')
    parser.add_argument('--source', default='s01', help='real session to derive from')
    parser.add_argument('--mode', choices=['exposure', 'rotations'], default='exposure')
    args=parser.parse_args()
    if not all(re.fullmatch(r'[A-Za-z0-9_-]+', v) for v in (args.participant, args.source)):
        raise SystemExit('Invalid participant or source session ID')
    base=ROOT/'data/raw'/args.participant
    src=args.source
    out=base/f'{src}-augmentations'  # synthetic derivatives live apart from real sessions
    source=base/src
    manifests=sorted(source.glob('*/samples.jsonl'))
    if not manifests: raise SystemExit(f'Original session {src} is missing')
    sessions = ('rotate-minus5', 'rotate-plus5') if args.mode == 'rotations' else ('mirror', 'exposure')
    for name in sessions:
        if (out/name).exists(): raise SystemExit(f'{src}-augmentations/{name} already exists; refusing to overwrite it')
    # Preflight every input before creating output folders.
    source_rows=[]
    for manifest in manifests:
        for line in manifest.read_text(encoding='utf-8').splitlines():
            if not line.strip(): continue
            row=json.loads(line)
            if row.get('augmentation'):
                raise SystemExit(f'{src} must contain original recordings, not derived images')
            image_path=(ROOT/str(row.get('image',''))).resolve()
            if not image_path.is_relative_to(source.resolve()) or not image_path.is_file():
                raise SystemExit(f'Missing or invalid source image: {image_path}')
            source_rows.append((row,image_path))
    generated=datetime.now(timezone.utc).isoformat()
    summaries={name:{'session':f'{src}-aug-{name}','variant':name,'source_session':src,'participant':args.participant,
                     'synthetic':True,'generated_utc':generated,'status':'generating',
                     'source_groups':sorted({recording_group(row) for row,_ in source_rows}),
                     'samples':0,'labels':{},'mode':args.mode} for name in sessions}
    for name in summaries:
        out.mkdir(exist_ok=True); (out/name).mkdir()
        (out/name/'augmentation.json').write_text(json.dumps(summaries[name],indent=2))
    detector=HandLandmarker(ROOT/'models/hand_landmarker.task',num_hands=2)
    handles={}
    try:
        last_label=None
        for row,image_path in source_rows:
            label=str(row['label'])
            if label!=last_label:
                print(f'Processing {label}; generated ' + ', '.join(f'{name}={summaries[name]["samples"]}' for name in sessions),flush=True)
                last_label=label
            image=cv2.imread(str(image_path))
            if image is None: raise RuntimeError('Cannot decode '+str(image_path))
            if args.mode == 'rotations':
                mirrored = horizontal_mirror(image)
                variants = [
                    (session, ('mirror' if is_mirrored else 'original') + f'_rot_{angle:+d}',
                     slight_rotation(mirrored if is_mirrored else image, angle),
                     {'type':'rotation','angle_degrees':angle,'mirrored':is_mirrored,
                      'canvas':'expanded; dark padding to prevent cropping'})
                    for session, angle in (('rotate-minus5', -5), ('rotate-plus5', 5))
                    for is_mirrored in (False, True)
                ]
            else:
                variants=[('mirror','mirror',horizontal_mirror(image),{'type':'horizontal_mirror'}),
                          ('exposure','dark',brightness(image,0.65),{'type':'brightness','multiplier':0.65}),
                          ('exposure','bright',brightness(image,1.35),{'type':'brightness','multiplier':1.35})]
            for session,variant,transformed,parameters in variants:
                output_dir=out/session/label
                (output_dir/'images').mkdir(parents=True,exist_ok=True)
                output_image=output_dir/'images'/f'{image_path.stem}_{variant}.jpg'
                if not cv2.imwrite(str(output_image),transformed,[cv2.IMWRITE_JPEG_QUALITY,95]):
                    raise RuntimeError('Image write failed: '+str(output_image))
                result=mirror_record(row) if variant=='mirror' else dict(row)
                if variant!='mirror':
                    # Detect on the saved pixels: brightness can affect detection and landmark estimates.
                    saved=cv2.imread(str(output_image))
                    hands=detector.detect(cv2.cvtColor(saved,cv2.COLOR_BGR2RGB))
                    result.update(detected_hands=len(hands),landmarks=None,handedness=None,handedness_score=None)
                    if len(hands)==1: result.update(hands[0])
                result.update(session=f'{src}-aug-{session}',image=str(output_image.relative_to(ROOT)),
                              synthetic=True,source_group=recording_group(row),
                              source_image=str(image_path.relative_to(ROOT)),
                              source_sample_id=f'{row["participant"]}/{row["session"]}/{label}/{row["captured_unix_ms"]}',
                              augmentation={**parameters,'generated_utc':generated})
                key=(session,label)
                if key not in handles:
                    handles[key]=(output_dir/'samples.jsonl').open('x',encoding='utf-8')
                handles[key].write(json.dumps(result,separators=(',',':'))+'\n')
                handles[key].flush()
                summary=summaries[session]
                summary['samples']+=1
                summary['labels'][label]=summary['labels'].get(label,0)+1
        for session,summary in summaries.items():
            summary['status']='completed'
            (out/session/'augmentation.json').write_text(json.dumps(summary,indent=2))
            print(f'{src}-augmentations/{session}: {summary["samples"]} generated samples; source group remains {summary["source_groups"]}',flush=True)
    finally:
        detector.close()
        for handle in handles.values(): handle.close()


if __name__=='__main__': main()
