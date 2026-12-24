"""Windows temperatures without admin rights, and a gate that holds heavy jobs while the machine is hot."""
from .gate import Decision, Gate, Level, Policy, StillHot, decide
from .sensors import ProcessLoad, Reading, cpu_zone_temp, nvidia_gpus, process_loads, ram_used, read_all

__version__ = "0.1.0"
__all__ = ["Decision", "Gate", "Level", "Policy", "ProcessLoad", "Reading", "StillHot", "__version__", "cpu_zone_temp",
           "decide", "nvidia_gpus", "process_loads", "ram_used", "read_all"]
