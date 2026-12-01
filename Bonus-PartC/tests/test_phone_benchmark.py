import csv
import io
import struct

import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier

from partc.phone_benchmark import PhoneBenchmark, export_forest


def fixture():
    x=np.random.default_rng(536).random((24,67)).astype('float32')
    y=np.asarray([f'class{i%12}' for i in range(24)])
    return RandomForestClassifier(n_estimators=2,random_state=536).fit(x,y),x,y


def test_export_uses_existing_phone_format(tmp_path):
    model,_,_=fixture()
    path=tmp_path/'forest.bin'; export_forest(model,path)
    with path.open('rb') as handle:
        assert struct.unpack('>ii',handle.read(8))==(0x43535246,1)
        length=struct.unpack('>H',handle.read(2))[0]
        assert handle.read(length)==b'canonical-xyz-direction-v2'
        assert struct.unpack('>?ii',handle.read(9))==(False,67,12)


@pytest.mark.parametrize('corrupt',[False,True])
def test_phone_timing_and_parity_validation(tmp_path,corrupt):
    model,x,y=fixture(); probabilities=model.predict_proba(x)
    buffer=io.StringIO(); writer=csv.writer(buffer)
    writer.writerow(['repeat','sample','inference_ns',*model.classes_])
    for repeat in range(3):
        for index,row in enumerate(probabilities):
            writer.writerow([repeat,index,1000000,*(row+.1 if corrupt else row)])
    bench=object.__new__(PhoneBenchmark); bench.remote='/data/local/tmp/test'
    bench.adb=lambda *args:buffer.getvalue() if 'app_process' in args else 'fixture'
    if corrupt:
        with pytest.raises(ValueError,match='parity failed'):
            bench(model,x,y,536,1,tmp_path,.55)
    else:
        result=bench(model,x,y,536,1,tmp_path,.55)
        assert result['phone_classifier_p50_ms']==1
        assert result['phone_classifier_p95_ms']==1
        assert result['phone_timed_predictions']==72
        assert result['phone_max_probability_error']==0
