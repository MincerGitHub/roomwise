"""One local pretrained call; external weights and upstream source stay optional."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
import torch

from .core import (RES, PREDICATES, ObjectFeatureVQVAE, Sg2ScDiffusion,
                   read_pickle, load_weights, scale, sample_fixed, decode)

DATA = Path(__file__).resolve().parent


class PretrainedProposer:
    """Load the exact same decoder once for all rooms in an allocation batch."""
    def __init__(self):
        self.stats = json.loads((DATA / "bedroom_stats.json").read_text(encoding="utf-8"))
        self.donors = json.loads((DATA / "appearance_proxies.json").read_text(encoding="utf-8"))["proxies"]
        bounds = RES / "objfeat_bounds.pkl"
        if hashlib.sha256(bounds.read_bytes()).hexdigest() != "e2f290af3fe934443fce03f8d2f34adbffaf7974dcab349d517723205d4d0d30":
            raise ValueError("Feature normalization metadata digest mismatch")
        torch.set_num_threads(4)
        self.vq = ObjectFeatureVQVAE("openshape_vitg14", "gumbel", **read_pickle(bounds))
        self.model = Sg2ScDiffusion(len(self.stats["object_types"]), len(PREDICATES))
        self.weights = [load_weights(self.vq, "threedfront_objfeat_vqvae_epoch_01999.pth"),
                   load_weights(self.model, "bedroom_sg2scdiffusion_objfeat_epoch_01999.pth")]

    def propose(self, request):
        scene = request["scene"]
        model_ids = set(request["model_item_ids"])
        items = [item for item in scene["items"] if item["id"] in model_ids]
        if not items:
            raise ValueError("No native model objects in this room")
        stats, donors, vq, model = self.stats, self.donors, self.vq, self.model
        indices = {item["id"]: index for index, item in enumerate(items)}
        edges = np.full((len(items), len(items)), len(PREDICATES), dtype=np.int64)
        reverse = [5, 6, 7, 8, 9, 0, 1, 2, 3, 4]
        for subject, predicate, target in request["graph_hints"]:
            if subject not in indices or target not in indices:
                continue
            a, b, p = indices[subject], indices[target], PREDICATES.index(predicate)
            edges[a, b], edges[b, a] = p, reverse[p]
        tr = np.asarray([[i["x"]-scene["room"]["width"]/2, i["height"]/2,
                          i["z"]-scene["room"]["depth"]/2] for i in items])
        sizes = np.asarray([[i["width"]/2, i["height"]/2, i["depth"]/2] for i in items])
        angles = np.deg2rad([i["rotation"] for i in items])
        locks = torch.tensor([[i["locked"] or i["id"] in request["fixed_ids"] for i in items]])
        # Unlocked x/z are not fixed conditions during diffusion. An in-range
        # placeholder avoids rejecting a valid room because an editable item starts
        # far outside the bedroom training coordinates; physical sizes stay exact.
        for j in range(len(items)):
            if not locks[0, j]:
                tr[j, 0] = tr[j, 2] = 0.
        fixed = torch.tensor(np.concatenate([scale(tr, stats["bounds_translations"]),
            scale(sizes, stats["bounds_sizes"]), np.cos(angles)[:, None], np.sin(angles)[:, None]], axis=-1),
            dtype=torch.float32).unsqueeze(0)
        x = torch.tensor([[stats["object_types"].index(i["category"]) for i in items]])
        codes = torch.tensor([[donors[i["category"]]["codes"] for i in items]], dtype=torch.long)
        with torch.no_grad():
            features = vq.reconstruct_from_indices(codes.reshape(-1, 4)).reshape(1, len(items), -1)
            torch.manual_seed(request["seed"])
            boxes = sample_fixed(model, x, torch.from_numpy(edges).unsqueeze(0), features,
                                 torch.ones_like(x), fixed, locks, 100)
        raw, proposal = decode(boxes[0], stats), deepcopy(scene)
        by_id = {item["id"]: item for item in proposal["items"]}
        for j, original in enumerate(items):
            item = by_id[original["id"]]
            if not locks[0, j]:
                item.update(x=raw["translations"][j][0]+scene["room"]["width"]/2,
                            z=raw["translations"][j][2]+scene["room"]["depth"]/2,
                            rotation=math.degrees(raw["angles_radians"][j]) % 360)
        return {"scene": proposal, "weights": self.weights,
                "source": "pretrained_graph_decoder", "appearance": "same_category_dataset_proxy",
                "graphHints": request["graph_hints"], "seed": request["seed"],
                "modelItemIds": [i["id"] for i in items]}


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    proposer = PretrainedProposer()
    if "tasks" in request:
        tasks = request["tasks"]
        if not 1 <= len(tasks) <= 12 or len({task["room_id"] for task in tasks}) != len(tasks):
            raise ValueError("Invalid house model batch")
        results = []
        for task in tasks:
            result = proposer.propose(task)
            results.append({"roomId": task["room_id"], **result})
        output = {"results": results, "weights": proposer.weights, "modelLoads": 1}
    else:
        output = proposer.propose(request)
    Path(sys.argv[2]).write_text(json.dumps(output), encoding="utf-8")


if __name__ == "__main__":
    main()
