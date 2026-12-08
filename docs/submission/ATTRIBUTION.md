# Attribution (CC BY 4.0 datasets and third-party weights)

The trained models in this repository were derived from the following works. Use and redistribution of the derived
model files must keep this attribution. No original media from these datasets is included in the repository or the
submission package.

- **Lameness:** UBC lameness hierarchy dataset, University of British Columbia Animal Welfare Program,
  Borealis, doi:10.5683/SP3/QF1VTK, licensed CC BY 4.0. Associated article doi:10.1016/j.compag.2025.110206.
  Changes: videos decoded and segmented to compute silhouette gait features; a linear model was fitted to the
  published expert gait scores. Labels were not modified.
- **Muzzle identity:** "Beef Cattle Muzzle/Noseprint database for individual identification", Xiong Y., Li G.,
  Erickson G. (2022), Zenodo, doi:10.5281/zenodo.6324361, licensed CC BY 4.0. Changes: images resized and augmented
  to fine-tune an embedding network; identity labels were not modified.
- **Body condition:** Ruchay et al., dairy cattle RGB-D body-condition-score dataset, Zenodo record 20290988,
  licensed CC BY 4.0. Changes: a sample of RGB frames (two per animal visit) was centre-cropped and resized to
  train a regression network; BCS labels were not modified.
- **Pretrained weights:** torchvision (BSD-3-Clause): LR-ASPP MobileNetV3-Large (VOC labels), ResNet-50
  IMAGENET1K_V2, MobileNetV3-Large IMAGENET1K_V2.
