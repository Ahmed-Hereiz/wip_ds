"""Open coding of the labels the coders marked Other (Zhang et al. Sec. 3.3: "if the existing taxonomy cannot
adequately capture an issue, we refine or extend the taxonomy by introducing new categories or subcategories").
Each Other is mapped to (category, subcategory); names not in Zhang et al.'s taxonomy are new (marked † in tables).
Grouped from the coders' descriptions in out/summary.txt (=== OTHER)."""

PLUGIN = "Plugin & Extension Errors"      # new root-cause category
LOGIC = "Implementation Logic Errors"     # new root-cause category
CAUSE = {
    5860: (PLUGIN, "Plugin-Core Version Skew"),            # plugin built against an older DSH API
    4827: (PLUGIN, "Plugin-Core Version Skew"),
    5716: (PLUGIN, "Plugin-Core Version Skew"),
    5881: (PLUGIN, "Plugin Composition Conflict"),         # built-in and third-party plugin register the same id
    9279: (PLUGIN, "Plugin Composition Conflict"),         # a plugin's listener overrides another plugin's guard
    1909: (PLUGIN, "Defective Plugin Code"),               # broken third-party plugin build crashes plugin load
    4223: (LOGIC, "Native Interop Error"),                 # unchecked pointer passed through FFI
    4622: (LOGIC, "Control-Flow Error"),                   # agent loop mixes turn outcome and step continuation
    7518: (LOGIC, "Control-Flow Error"),                   # assumes error.stack is writable
    5740: (LOGIC, "Incomplete Feature Wiring"),            # backend flow not exposed in the UI
    6911: (LOGIC, "Data Transformation Error"),            # tool results serialized twice for the provider
    2872: (LOGIC, "Data Transformation Error"),            # usage double-counted across forked sessions
    4473: ("State & Context Management", "Stale State Snapshot"),
    5292: ("Environment & Platform Compatibility", "Browser Incompatibility"),
    3520: ("Environment & Platform Compatibility", "Browser Incompatibility"),
    6096: ("Environment & Platform Compatibility", "Browser Incompatibility"),
    10827: ("Performance & Resource Limits", "Resource Leak / Accumulation"),
    2786: ("Performance & Resource Limits", "Resource Leak / Accumulation"),
    6747: ("Performance & Resource Limits", "Inefficient Processing"),     # quadratic re-parsing of streamed args
    3305: ("Performance & Resource Limits", "Inefficient Processing"),     # unstable prefix defeats prompt caching
    7661: ("Permissions & Security", "Sandbox Boundary Not Enforced"),
}
SYMPTOM = {
    8457: ("Performance Degradation", "Excessive Memory Use"),
    2786: ("Performance Degradation", "Excessive Memory Use"),
    10181: ("Performance Degradation", "Slow Response"),
    3305: ("Performance Degradation", "Slow Response"),
    9404: ("Session & State Management", "Context Compaction Failure"),
    9255: ("Session & State Management", "Context Compaction Failure"),
}
LOCATION = {n: "Plugin System" for n in (328, 2667, 9937, 5881, 2392, 4827, 5716, 7518, 7978, 10883, 1909)}
LOCATION.update({n: "Packaging & Distribution" for n in (10742, 9995, 8140, 8364, 10677, 8127)})
