"""Use the production Java forest on a real USB-connected Android phone."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import zipfile

import numpy as np
from sklearn.metrics import accuracy_score, f1_score, classification_report, confusion_matrix

from .adb import adb_path

REPO=Path(__file__).resolve().parents[3]


def export_forest(model, destination):
    def string(handle, value):
        raw=str(value).encode('ascii'); handle.write(struct.pack('>H',len(raw))); handle.write(raw)
    with destination.open('wb') as handle:
        handle.write(struct.pack('>ii',0x43535246,1)); string(handle,'canonical-xyz-direction-v2')
        handle.write(struct.pack('>?ii',False,67,len(model.classes_)))
        for label in model.classes_: string(handle,label)
        handle.write(struct.pack('>i',len(model.estimators_)))
        for estimator in model.estimators_:
            tree=estimator.tree_; handle.write(struct.pack('>i',tree.node_count))
            for node in range(tree.node_count):
                handle.write(struct.pack('>iiid',int(tree.children_left[node]),int(tree.children_right[node]),int(tree.feature[node]),float(tree.threshold[node])))
                if tree.children_left[node]==-1:
                    values=tree.value[node,0].astype(np.float64); values/=values.sum()
                    handle.write(values.astype('>f8').tobytes())


def build(output):
    output.mkdir(parents=True,exist_ok=False)
    jdk=Path('C:/Program Files/Android/Android Studio/jbr/bin')
    sdk=Path(os.environ['LOCALAPPDATA'])/'Android/Sdk'
    versions=sorted((sdk/'build-tools').iterdir(),key=lambda p:tuple(int(x) for x in p.name.split('.') if x.isdigit()))
    d8=versions[-1]/'d8.bat'
    classes=output/'classes'; classes.mkdir()
    sources=[REPO/'project A/stream-common/src/main/java/edu/purdue/cs536/smartglass/protocol/GestureForest.java',
             REPO/'Bonus-PartC/android/PhoneForestBenchmark.java']
    subprocess.run([str(jdk/'javac.exe'),'--release','8','-d',str(classes),*map(str,sources)],check=True)
    dex=output/'dex'; dex.mkdir()
    env=os.environ.copy(); env['JAVA_HOME']=str(jdk.parent)
    subprocess.run([str(d8),'--min-api','26','--output',str(dex),*map(str,classes.rglob('*.class'))],check=True,env=env)
    jar=output/'phone-benchmark.jar'
    with zipfile.ZipFile(jar,'w') as handle: handle.write(dex/'classes.dex','classes.dex')
    (output/'source_hashes.json').write_text(json.dumps({str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},indent=2))
    return jar


class PhoneBenchmark:
    def __init__(self, serial, jar, root):
        self.serial=serial
        self.remote='/data/local/tmp/partc-kfold-'+hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:10]
        self.adb('shell','mkdir','-p',self.remote)
        self.adb('push',str(jar),self.remote+'/benchmark.jar')
        self.info={'serial':serial,'model':self.adb('shell','getprop','ro.product.model').strip(),
                   'android':self.adb('shell','getprop','ro.build.version.release').strip(),
                   'remote_directory':self.remote,'execution':'Android ART app_process, production GestureForest.predict',
                   'scope':'Classifier only; features normalized on host. Not foreground-app or full camera/landmarker latency.',
                   'warmup_predictions':500,'repetitions':3}
        (root/'phone.json').write_text(json.dumps(self.info,indent=2))

    def adb(self,*args):
        return subprocess.run([str(adb_path()),'-s',self.serial,*args],capture_output=True,text=True,check=True,timeout=300).stdout

    def __call__(self, model, features, truth, seed, fold, output, threshold):
        target=output/'phone'/f'seed-{seed}-fold-{fold}'; target.mkdir(parents=True)
        forest=target/'forest.bin'; export_forest(model,forest)
        samples=target/'features.bin'
        with samples.open('wb') as handle:
            handle.write(struct.pack('>i',len(features))); handle.write(np.asarray(features,dtype='>f4').tobytes())
        before=self.adb('shell','dumpsys','battery')
        self.adb('push',str(forest),self.remote+'/forest.bin')
        self.adb('push',str(samples),self.remote+'/features.bin')
        raw=self.adb('shell','env','CLASSPATH='+self.remote+'/benchmark.jar',
                     'app_process','/system/bin','edu.purdue.cs536.smartglass.benchmark.PhoneForestBenchmark',
                     self.remote+'/forest.bin',self.remote+'/features.bin','3',str(seed))
        (target/'phone_predictions.csv').write_text(raw,encoding='utf-8')
        (target/'device_state.json').write_text(json.dumps({'battery_before':before,
              'battery_after':self.adb('shell','dumpsys','battery'),
              'thermal_after':self.adb('shell','dumpsys','thermalservice')},indent=2))
        rows=list(csv.DictReader(io.StringIO(raw)))
        if len(rows)!=3*len(features): raise ValueError('Incomplete phone inference output')
        expected=model.predict_proba(features)
        scores=np.empty_like(expected); latency=[]; seen=set(); worst=0.
        for row in rows:
            index=int(row['sample']); repeat=int(row['repeat'])
            if not 0<=index<len(features) or not 0<=repeat<3 or (repeat,index) in seen:
                raise ValueError('Invalid or duplicate phone sample')
            seen.add((repeat,index))
            probability=np.asarray([float(row[label]) for label in model.classes_])
            worst=max(worst,float(np.max(np.abs(probability-expected[index]))))
            if not np.isfinite(probability).all(): raise ValueError('Nonfinite phone probabilities')
            scores[index]=probability; latency.append(int(row['inference_ns'])/1e6)
        if worst>1e-10: raise ValueError(f'Phone/Python model export parity failed: {worst}')
        best=scores.argmax(axis=1); predicted=model.classes_[best].copy()
        predicted[scores[np.arange(len(scores)),best]<threshold]='unknown'
        result={'phone_classifier_p50_ms':float(np.percentile(latency,50)),
            'phone_classifier_p95_ms':float(np.percentile(latency,95)),
            'phone_classifier_mean_ms':float(np.mean(latency)), 'phone_timed_predictions':len(latency),
            'phone_accuracy':accuracy_score(truth,predicted),
            'phone_macro_f1':f1_score(truth,predicted,labels=model.classes_,average='macro',zero_division=0),
            'phone_max_probability_error':worst,
            'phone_per_class':classification_report(truth,predicted,labels=model.classes_,output_dict=True,zero_division=0),
            'phone_confusion_matrix':confusion_matrix(truth,predicted,labels=model.classes_).tolist()}
        (target/'summary.json').write_text(json.dumps(result,indent=2))
        return result
