"""Open coding of the labels the coders marked Other in the plugin-issue sample (out/summary.txt, === OTHER), and
consistency fixes of the bug filter decided when merging the batches."""

CAUSE = {
    "ranxianglei/billion-context#2838": ("Configuration & Setup", "Installation & Update Problems"),  # assumes PyYAML installed
    "dsh-market/dsh-market#603": ("Permissions & Security", "Missing Access Control"),  # plugin HTTP routes skip host auth
}
SYMPTOM = {
    "ranxianglei/billion-context#3077": ("Image & Media Handling", "Audio Playback Errors"),
}
LOCATION = {}
# A flaky CI test is not a defect users meet: coded off_topic in one batch (#2882) and as a bug in another (#4301);
# both are excluded as test issues (Zhang et al.'s exclusion of test issues).
EXCLUDE = {"ranxianglei/billion-context#4301": "test", "ranxianglei/billion-context#2882": "test"}
