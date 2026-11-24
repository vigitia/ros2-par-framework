// Written by Claude Code
//
// The wizard's projector, drawn from a few shapes so it scales and needs no image file: a grey body with air vents and
// its lens barrel pointing down, and the pale colour of its light and lens glass. Seen from the front it shows its
// wide face; seen from the side its narrow one, as a real projector is much wider than it is thick. The setup drawing
// (setup_drawing_view.dart) draws it at the projector's place.

import 'package:flutter/material.dart';

import '../../config/wizard_colors.dart';

// The projector's shape at scale 1, in Flutter's logical pixels: a body wider than deep with its lens barrel pointing
// down, out of the body's lower edge. Width, depth and thickness follow a typical projector's proportions (about
// 30 x 23 x 10 cm); pointing down, its depth is the body's height in the drawing.
const double projectorBodyWidthLogicalPx = 120;
/// The body's width seen from the side: the projector's thickness.
const double projectorBodySideWidthLogicalPx = 44;
const double projectorBodyDepthLogicalPx = 92;
const double projectorBodyCornerRadiusLogicalPx = 10;
const double projectorLensWidthLogicalPx = 30;
const double projectorLensLengthLogicalPx = 14;
const double projectorLensGlassThicknessLogicalPx = 4;
const double projectorVentLineLengthLogicalPx = 30;
const double projectorSideVentLineLengthLogicalPx = 20;
const double projectorVentLineSpacingLogicalPx = 8;
const double projectorVentLineThicknessLogicalPx = 2;
const int projectorVentLineCount = 3;

/// The body's rectangle of a projector pointing down with its lens exit (where the light leaves) at lensExitPoint, at
/// scale (1 = the sizes above), seen from the front or, with isSeenFromSide, from the side. Also for hit tests.
Rect getDownwardProjectorBodyRect(Offset lensExitPoint, double scale, {required bool isSeenFromSide}) {
  double bodyWidthLogicalPx = projectorBodyWidthLogicalPx;
  if (isSeenFromSide) {
    bodyWidthLogicalPx = projectorBodySideWidthLogicalPx;
  }
  final double bodyWidth = bodyWidthLogicalPx * scale;
  final double bodyDepth = projectorBodyDepthLogicalPx * scale;
  final double lensLength = projectorLensLengthLogicalPx * scale;
  final double bodyTopY = lensExitPoint.dy - lensLength - bodyDepth;
  return Rect.fromLTWH(lensExitPoint.dx - bodyWidth / 2, bodyTopY, bodyWidth, bodyDepth);
}

/// Draws the projector pointing down, its lens exit at lensExitPoint, at scale, seen from the front or, with
/// isSeenFromSide, from the side (see getDownwardProjectorBodyRect). The lens is round, so it is equally wide from
/// both sides. Returns the body's rectangle.
Rect paintDownwardProjector(Canvas canvas, Offset lensExitPoint, double scale, {required bool isSeenFromSide}) {
  final double lensWidth = projectorLensWidthLogicalPx * scale;
  final double lensLength = projectorLensLengthLogicalPx * scale;
  final double lensTopY = lensExitPoint.dy - lensLength;

  final Paint bodyPaint = Paint()..color = WizardColors.projectorBodyColor;
  final Rect bodyRect = getDownwardProjectorBodyRect(lensExitPoint, scale, isSeenFromSide: isSeenFromSide);
  final Radius bodyCornerRadius = Radius.circular(projectorBodyCornerRadiusLogicalPx * scale);
  canvas.drawRRect(RRect.fromRectAndRadius(bodyRect, bodyCornerRadius), bodyPaint);

  _paintProjectorVentLines(canvas, bodyRect, scale, isSeenFromSide);

  final Paint lensPaint = Paint()..color = WizardColors.projectorLensAndVentsColor;
  final Rect lensRect = Rect.fromLTWH(lensExitPoint.dx - lensWidth / 2, lensTopY, lensWidth, lensLength);
  canvas.drawRect(lensRect, lensPaint);

  final double lensGlassThickness = projectorLensGlassThicknessLogicalPx * scale;
  final Paint lensGlassPaint = Paint()..color = WizardColors.projectorLightColor;
  final Rect lensGlassRect = Rect.fromLTWH(lensExitPoint.dx - lensWidth / 2, lensExitPoint.dy - lensGlassThickness,
      lensWidth, lensGlassThickness);
  canvas.drawRect(lensGlassRect, lensGlassPaint);
  return bodyRect;
}

/// A few short dark lines on the body to read as a projector's air vents: left of the lens from the front, centred
/// and shorter on the narrow side.
void _paintProjectorVentLines(Canvas canvas, Rect bodyRect, double scale, bool isSeenFromSide) {
  final Paint ventLinePaint = Paint()
    ..color = WizardColors.projectorLensAndVentsColor
    ..strokeWidth = projectorVentLineThicknessLogicalPx * scale;
  double ventLineStartX = bodyRect.left + 14 * scale;
  double ventLineEndX = ventLineStartX + projectorVentLineLengthLogicalPx * scale;
  if (isSeenFromSide) {
    final double sideVentLineLength = projectorSideVentLineLengthLogicalPx * scale;
    ventLineStartX = bodyRect.center.dx - sideVentLineLength / 2;
    ventLineEndX = ventLineStartX + sideVentLineLength;
  }
  // Above the lower edge, so they stay visible when the body's back part is cut off.
  final double lowestVentLineY = bodyRect.bottom - 14 * scale;
  for (int ventLineIndex = 0; ventLineIndex < projectorVentLineCount; ventLineIndex++) {
    final double ventLineY = lowestVentLineY - ventLineIndex * projectorVentLineSpacingLogicalPx * scale;
    canvas.drawLine(Offset(ventLineStartX, ventLineY), Offset(ventLineEndX, ventLineY), ventLinePaint);
  }
}
