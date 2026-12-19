"""Chart analysis: candle anatomy (video 4) and market structure (video 7).

Pure functions over candles, independent of the data source, so they work the same
on simulated data today and on any real feed plugged into `app.data` later.
"""
from app.analysis.candles import CandleAnalysis, CandleParams, analyze_candles
from app.analysis.structure import StructureParams, StructureResult, analyze_structure, internal_realignments

__all__ = ["CandleAnalysis", "CandleParams", "analyze_candles", "StructureParams", "StructureResult",
           "analyze_structure", "internal_realignments"]
