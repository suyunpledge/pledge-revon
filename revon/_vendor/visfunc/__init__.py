"""VisFunc (SVSG 5.2.1) native recognition modules, from svsg/recognition.

Source: suyunpledge/VisFunc, 92cf3e1 with UIA password/COM updates and the
window identity and case-insensitive role matching from 791c20d.
Revon's scoped enumeration filters by PID and password status before caching
individual matches and omits field values. Window-scoped runtime ID selection
follows VisFunc's motionspec agent reviewed at 04d2628.
geometry.py is from svsg/recognition at b51b313 and maps normalized model
observations and independent crop reviews back to original raster pixels.
"""
