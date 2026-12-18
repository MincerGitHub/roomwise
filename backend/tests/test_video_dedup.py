"""Identity association regression cases; not an accuracy benchmark."""
import numpy as np
from roomwise.video import ShortTracker, appearance_descriptor, appearance_similarity
from roomwise.furniture_segmentation import encode_mask


def item(box=(.1,.1,.3,.5), category="chair", feature=True, confidence=.8):
    result = dict(category=category, label=category, confidence=confidence, bbox=list(box),
                  objectId="original", segmentUrl="/original")
    if feature:
        result["_appearance"] = (np.array([1.,0.]), np.array([1.,0.]))
    return result


def test_changed_angle_and_return_merge_with_distinctive_appearance():
    tracker = ShortTracker(max_gap=2)
    tracker.update([item()], 0, "/first")
    tracker.update([item((.32,.1,.52,.5))], 1, "/second")
    tracker.update([item((.4,.1,.6,.5), confidence=.9)], 12, "/return")
    candidates = tracker.candidates()
    assert len(candidates) == 1
    assert candidates[0]["observations"] == 3
    assert candidates[0]["frameUrl"] == "/return"
    assert "_appearance" not in candidates[0]


def test_related_classes_merge_only_with_appearance():
    for features, expected in [(True, 1), (False, 2)]:
        tracker = ShortTracker()
        tracker.update([item(category="cabinet", feature=features)], 0, "/a")
        tracker.update([item(category="wardrobe", feature=features)], 1, "/b")
        assert len(tracker.candidates()) == expected


def test_two_identical_chairs_stay_distinct_in_same_frame():
    tracker = ShortTracker()
    pair = [item(), item((.6,.1,.8,.5))]
    tracker.update(pair, 0, "/a")
    tracker.update(list(reversed(pair)), 1, "/b")
    assert len(tracker.candidates()) == 2
    assert all(c["observations"] == 2 for c in tracker.candidates())


def test_ambiguous_return_is_not_merged_into_either_chair():
    tracker = ShortTracker(max_gap=2)
    tracker.update([item(), item((.6,.1,.8,.5))], 0, "/a")
    tracker.update([item((.35,.1,.55,.5))], 10, "/b")
    assert len(tracker.candidates()) == 3


def test_different_appearance_at_same_position_stays_separate():
    tracker = ShortTracker()
    tracker.update([item()], 0, "/a")
    other = item()
    other["_appearance"] = (np.array([0.,1.]), np.array([0.,1.]))
    tracker.update([other], 1, "/b")
    assert len(tracker.candidates()) == 2


def test_missing_appearance_does_not_join_distant_frames():
    tracker = ShortTracker(max_gap=2)
    tracker.update([item(feature=False)], 0, "/a")
    tracker.update([item(feature=False)], 10, "/b")
    assert len(tracker.candidates()) == 2


def test_masked_features_ignore_background_and_distinguish_colour():
    frame = np.zeros((80,80,3), dtype=np.uint8)
    mask = np.zeros((80,80), dtype=bool)
    mask[10:70,10:70] = True
    frame[10:40,10:70] = (10,10,180)
    frame[40:70,10:70] = (10,10,80)
    obj = {"mask": encode_mask(mask)}
    first = appearance_descriptor(frame, obj)
    changed = frame.copy()
    changed[~mask] = 255
    assert appearance_similarity(first, appearance_descriptor(changed, obj)) > .99
    changed[mask] = changed[mask][:, ::-1]
    assert appearance_similarity(first, appearance_descriptor(changed, obj)) < .8


def test_best_candidate_keeps_its_matching_source_ids():
    tracker = ShortTracker()
    tracker.update([item(confidence=.9)], 0, "/a")
    other = item(confidence=.8)
    other.update(objectId="other", segmentUrl="/other")
    tracker.update([other], 1, "/b")
    result = tracker.candidates()[0]
    assert (result["frameUrl"], result["objectId"], result["segmentUrl"]) == ("/a", "original", "/original")
