# Sample media for the demo journeys (not shipped: retrieve from the primary records)

The demo and the full-stack journeys use real, decodable cattle media from the CC BY 4.0 datasets in
`ml/DATASETS.md`. The files are **not** in the repository or the package. Retrieve them like this (into a directory
outside the repository, e.g. `../maaducare-data/e2e_media/`):

| File used | Source | How to get it |
|---|---|---|
| `walk_ubc_5087.mp4` (walking video, lame cow, expert GS 3.87; **in the lameness training set**, so its score is an in-sample demonstration only) | UBC lameness hierarchy, file `280521_pm_MVI_0180_short_27_5087.MP4` | Borealis dataset doi:10.5683/SP3/QF1VTK → download that file (MD5 in the Dataverse file list) |
| `muzzle_0600_enrol_{1,2,3}.jpg` (DSCF camera) and `muzzle_0600_query_dji.jpg` (DJI camera: **changed camera**) | Muzzle database, folder `cattle_0600` (a **test** identity: never used for training or thresholds) | Zenodo 6324361 → `BeefCattle_Muzzle_database.zip` (MD5 f2b19d9b…), members `cattle_0600_DSCF3910/3911/3913.jpg`, `cattle_0600_DJI_0141.jpg` |
| `muzzle_newanimal_query.jpg` | Muzzle database, `cattle_0300` (test identity, not enrolled in the demo) | same zip, first file of `cattle_0300` |
| `bcs_test_*.jpg` | Ruchay BCS dataset, frames of **test** animals | `python ml/bcs/sample_frames.py` then pick rows of animals listed under `test` in `animal_split.json` |
| `neg_*.mp4` (too short, rotated, two cows side by side, truncated file, cow leaving frame), `neg_muzzle_{dark,blur}.jpg`, `neg_side_frame.jpg` | Derived from the files above with ffmpeg / OpenCV | `ml/tools/make_e2e_media.sh` |

All files above are rebuilt in one step by `ml/tools/make_e2e_media.sh <ubc dir> <muzzle zip> <bcs sample dir> ml/bcs/animal_split.json <out dir>`.

The demo uses dataset photos uploaded through the phone UI. These are **not phone field captures**. No field test
with a physical phone and live animals has been done (see LIMITATIONS.md).
