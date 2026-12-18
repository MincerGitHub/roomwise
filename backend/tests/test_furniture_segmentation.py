from io import BytesIO
import base64
import numpy as np
from PIL import Image
import pytest
from roomwise import furniture_segmentation as segmentation


def test_cutout_removes_background_and_preserves_holes():
    image = Image.new("RGB", (100, 100), (210, 30, 20))
    mask = np.zeros((100, 100), dtype=bool)
    mask[10:90, 10:90] = True
    mask[35:65, 35:65] = False
    result = segmentation.cutout(image, mask)
    output = Image.open(BytesIO(base64.b64decode(result["image"].split(",")[1])))
    assert min(output.size) >= 128
    assert min(output.getpixel((80, 80))) > 245
    assert min(output.getpixel((0, 0))) > 245
    assert output.getpixel((50, 50))[0] > 180
    assert output.getpixel((50, 50))[1] < 60
    assert result["bbox"] == [.1, .1, .9, .9]


def test_empty_mask_does_not_fall_back_to_original():
    assert segmentation.cutout(Image.new("RGB", (100, 100)), np.zeros((100, 100))) is None


def test_invalid_and_oversized_input_is_rejected():
    for data in [b"", b"not an image", b"x" * (10 * 1024 * 1024 + 1)]:
        with pytest.raises(segmentation.SegmentationError):
            segmentation.decode_image(data)


def test_missing_model_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setattr(segmentation, "MODEL_PATH", tmp_path / "missing.pt")
    output = BytesIO();Image.new("RGB", (100, 100)).save(output, "PNG")
    with pytest.raises(segmentation.SegmentationError):
        segmentation.segment(output.getvalue())
    assert not segmentation._lock.locked()


def test_cleanup_removes_specks_but_preserves_legs_and_holes():
    mask = np.zeros((200, 200), dtype=bool)
    mask[30:150, 30:150] = True
    mask[60:110, 60:110] = False
    mask[20, 20] = True
    mask[40:140, 170:172] = True
    cleaned = segmentation.clean_mask(mask)
    assert not cleaned[20, 20]
    assert not cleaned[80, 80]
    assert cleaned[40:140, 170:172].all()
    assert cleaned[30:60, 30:150].all()


def test_clean_cutout_keeps_background_white_and_does_not_mutate_input():
    mask = np.zeros((100, 100), dtype=bool)
    mask[20:80, 20:80] = True
    mask[40:60, 40:60] = False
    original = mask.copy()
    image = Image.new("RGB", (100, 100), (20, 30, 200))
    result = segmentation.cutout(image, mask, clean=True)
    output = Image.open(BytesIO(base64.b64decode(result["image"].split(",")[1])))
    assert min(output.getpixel((80, 80))) > 245
    assert min(output.getpixel((0, 0))) > 245
    assert np.array_equal(mask, original)
    assert segmentation.cutout(image, np.zeros_like(mask), clean=True) is None


def test_full_resolution_is_kept_for_refinement():
    stream = BytesIO()
    Image.new("RGB", (2200, 1400), "white").save(stream, "JPEG")
    assert segmentation.decode_image(stream.getvalue()).size == (2200, 1400)


def test_instance_selection_recovers_missing_leg_and_rejects_neighbor():
    coarse = np.zeros((160, 160), bool)
    coarse[30:80, 30:80] = True
    fine = coarse.copy()
    fine[70:140, 35:40] = True
    fine[40:90, 110:140] = True
    fine[45:55, 45:55] = False
    result = segmentation.select_instance(fine, coarse)
    assert result[120, 37]
    assert not result[60, 120]
    assert not result[50, 50]


def test_click_correction_restores_pixels_and_removes_local_background():
    image = Image.new("RGB", (100, 100), "white")
    pixels = np.asarray(image).copy()
    pixels[20:80, 20:80] = (120, 50, 20)
    stream = BytesIO(); Image.fromarray(pixels).save(stream, "PNG")
    mask = np.zeros((100, 100), bool);mask[25:75, 25:75] = True
    keep = segmentation.correct_mask(stream.getvalue(), segmentation.encode_mask(mask), [{"x":.22,"y":.5,"mode":"keep"}])
    recovered = np.asarray(Image.open(BytesIO(base64.b64decode(keep["mask"].split(",")[1])))) > 0
    assert recovered[50, 22]
    assert not recovered[5, 5]
    remove = segmentation.correct_mask(stream.getvalue(), keep["mask"], [{"x":.5,"y":.5,"mode":"remove"}])
    removed = np.asarray(Image.open(BytesIO(base64.b64decode(remove["mask"].split(",")[1])))) > 0
    assert not removed[50, 50]
    assert removed[30, 30]
    with pytest.raises(segmentation.SegmentationError):
        segmentation.correct_mask(stream.getvalue(), keep["mask"], [{"x":2,"y":.5,"mode":"keep"}])


def test_quality_warnings_for_clipping_and_lost_area():
    coarse = np.zeros((100, 100), bool);coarse[:80, 20:80] = True
    fine = np.zeros_like(coarse);fine[20:40, 20:40] = True
    assert len(segmentation.quality_warnings(coarse, fine)) == 2


def test_refinement_crop_includes_detection_box_and_context():
    mask = np.zeros((200, 200), bool)
    mask[60:100, 70:120] = True
    bounds = segmentation.refinement_bounds(Image.new("RGB", (200, 200)), mask, [.25, .2, .7, .85])
    assert bounds[0] < 50 and bounds[1] < 40
    assert bounds[2] > 140 and bounds[3] > 170
    assert segmentation.refinement_bounds(Image.new("RGB", (200, 200)), mask)[3] >= 116


def test_lost_thin_leg_is_detected_even_when_total_area_barely_changes():
    coarse = np.zeros((200, 200), bool)
    coarse[20:120, 30:150] = True
    coarse[120:185, 40:43] = True
    fine = coarse.copy()
    fine[130:, :] = False
    assert fine.sum() / coarse.sum() > .98
    assert segmentation.refinement_loses_parts(coarse, fine)


def test_small_edge_correction_and_new_hole_are_allowed():
    coarse = np.zeros((200, 200), bool)
    coarse[20:180, 20:180] = True
    fine = np.zeros_like(coarse)
    fine[22:178, 22:178] = True
    fine[80:100, 80:100] = False
    assert not segmentation.refinement_loses_parts(coarse, fine)


def test_detached_leg_loss_detected_despite_added_background():
    coarse = np.zeros((200, 200), bool)
    coarse[20:100, 20:100] = True
    coarse[110:180, 40:43] = True
    fine = coarse.copy()
    fine[110:, :] = False
    fine[20:100, 100:140] = True
    assert segmentation.refinement_loses_parts(coarse, fine)


def test_instance_selection_preserves_leg_with_small_supported_tip():
    coarse = np.zeros((200, 200), bool)
    coarse[20:90, 20:100] = True
    coarse[100:102, 40:42] = True
    fine = coarse.copy()
    fine[100:180, 40:42] = True
    fine[100:180, 150:160] = True
    result = segmentation.select_instance(fine, coarse)
    assert result[175, 40]
    assert not result[175, 155]


def test_refinement_returns_original_mask_when_leg_is_lost(monkeypatch):
    coarse = np.zeros((200, 200), bool)
    coarse[20:120, 30:150] = True
    coarse[120:185, 40:43] = True
    fine = coarse.copy()
    fine[130:, :] = False
    monkeypatch.setattr(segmentation, "refine_mask", lambda image, mask: fine)
    item = {"id": "chair-1", "mask": segmentation.encode_mask(coarse), "cleanImage": "stale"}
    result = segmentation.refine_object(Image.new("RGB", (200, 200), "red"), item)
    actual = np.asarray(Image.open(BytesIO(base64.b64decode(result["cleanMask"].split(",")[1])))) > 0
    assert np.array_equal(actual, coarse)
    assert result["id"] == "chair-1"
    assert any("已保留原始分割" in warning for warning in result["warnings"])
    assert item["cleanImage"] == "stale"
