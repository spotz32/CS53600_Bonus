import numpy as np
from gesture_app.augmentation import mirror_record, horizontal_mirror, brightness, slight_rotation
import pytest
from gesture_app.data import classifier_rows, recording_group


def test_mirror_changes_handedness_and_coordinates_without_changing_source():
    original={'landmarks':[[.2,.3,.4]],'handedness':'Right'}
    mirrored=mirror_record(original)
    assert mirrored['landmarks']==[[.8,.3,.4]]
    assert mirrored['handedness']=='Left'
    assert original['landmarks']==[[.2,.3,.4]]
    image=np.array([[[10,20,30],[40,50,60]]],dtype=np.uint8)
    assert np.array_equal(horizontal_mirror(image),image[:,::-1])


def test_brightness_clips_and_preserves_shape():
    image=np.array([[[0,100,250]]],dtype=np.uint8)
    assert brightness(image,1.35).tolist()==[[[0,135,255]]]
    assert brightness(image,.65).tolist()==[[[0,65,162]]]


def test_derivatives_cannot_be_split_into_independent_recording_groups():
    points=[[i*.01,-i*.02,0] for i in range(21)]
    records=[{'label':'open_palm','landmarks':points,'handedness':'Right',
              'participant':'p01','session':name,**({'source_group':'p01/s01'} if name!='s01' else {})}
             for name in ('s01','s02','s03')]
    assert classifier_rows(records)[2]==['p01/s01']*3
    assert recording_group({'participant':'p02','session':'s01'})=='p02/s01'


@pytest.mark.parametrize('angle', [-5,5])
def test_rotation_expands_canvas_and_preserves_edge_content(angle):
    image=np.zeros((120,160,3),dtype=np.uint8)
    image[10:110,5:15]=255
    image[10:110,145:155]=255
    result=slight_rotation(image,angle)
    assert result.shape[0]>image.shape[0] and result.shape[1]>image.shape[1]
    assert result.dtype==image.dtype
    # Both near-edge bars must survive without a meaningful loss of content.
    assert np.count_nonzero(result[:,:,0]>200)>.90*np.count_nonzero(image[:,:,0]>200)


def test_rotation_directions_are_distinct_and_large_angles_rejected():
    image=np.zeros((120,160,3),dtype=np.uint8)
    image[20:35,20:80]=255
    assert not np.array_equal(slight_rotation(image,-5),slight_rotation(image,5))
    with pytest.raises(ValueError): slight_rotation(image,180)
