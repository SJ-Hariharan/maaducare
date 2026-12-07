"""Export torchvision LR-ASPP MobileNetV3 (COCO-subset/VOC labels, BSD-3 torchvision weights) to ONNX.

Input: uint8 RGB tensor [1, 360, 640, 3]. Output: int64 label map [1, 360, 640] (VOC: 10 = cow, 15 = person).
Normalisation is inside the graph so the sandbox needs only onnxruntime + numpy.
"""
import hashlib, json, os, sys
import torch, torchvision, torchvision.models.segmentation as s

out = sys.argv[1]
W = s.LRASPP_MobileNet_V3_Large_Weights.DEFAULT

class Seg(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.m = s.lraspp_mobilenet_v3_large(weights=W).eval()
        self.register_buffer("mean", torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1))
    def forward(self, x):
        x = x.permute(0, 3, 1, 2).float() / 255.0
        x = (x - self.mean) / self.std
        return self.m(x)["out"].argmax(1)

model = Seg().eval()
dummy = torch.zeros(1, 360, 640, 3, dtype=torch.uint8)
torch.onnx.export(model, dummy, out, input_names=["rgb"], output_names=["labels"], opset_version=17, dynamo=False)
h = hashlib.sha256(open(out, "rb").read()).hexdigest()
print(json.dumps({"file": os.path.basename(out), "sha256": h, "bytes": os.path.getsize(out),
                  "torch": torch.__version__, "torchvision": torchvision.__version__, "weights": W.url}))
