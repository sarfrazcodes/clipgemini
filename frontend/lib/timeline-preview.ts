import type { TimelineClipSpec } from "@/types/editing-plan";

export interface ActiveVisualFrame {
  clip: TimelineClipSpec;
  targetSourceTime: number;
  isAtTimelineEnd: boolean;
}

/**
 * Resolve which visual clip (video or image) and exact source timestamp
 * should be displayed at the given playheadSec.
 * Handles exact end-of-timeline by showing the final frame of the last clip.
 */
export function resolveActiveVisualClip(
  clips: TimelineClipSpec[],
  playheadSec: number
): ActiveVisualFrame | null {
  const visualClips = clips
    .filter((c) => c.enabled && c.item_type !== "audio")
    .sort((a, b) => a.timeline_start_sec - b.timeline_start_sec);

  if (visualClips.length === 0) {
    return null;
  }

  const clampedPlayhead = Math.max(0, playheadSec);

  for (const clip of visualClips) {
    const clipEnd = clip.timeline_start_sec + clip.clip_duration_seconds;
    if (clampedPlayhead >= clip.timeline_start_sec && clampedPlayhead < clipEnd) {
      const elapsedOut = clampedPlayhead - clip.timeline_start_sec;
      const rawSource = clip.source_start_sec + elapsedOut * clip.playback_speed;
      const targetSourceTime = Math.min(
        Math.max(clip.source_start_sec, rawSource),
        Math.max(clip.source_start_sec, clip.source_end_sec - 0.04)
      );
      return {
        clip,
        targetSourceTime,
        isAtTimelineEnd: false,
      };
    }
  }

  // Playhead is at or past the end of the last clip -> show last available frame
  const lastClip = visualClips[visualClips.length - 1];
  const lastEnd = lastClip.timeline_start_sec + lastClip.clip_duration_seconds;
  if (clampedPlayhead >= lastEnd - 0.001) {
    return {
      clip: lastClip,
      targetSourceTime: Math.max(
        lastClip.source_start_sec,
        lastClip.source_end_sec - 0.04
      ),
      isAtTimelineEnd: true,
    };
  }

  // Fallback to first clip if playhead precedes first clip
  const firstClip = visualClips[0];
  return {
    clip: firstClip,
    targetSourceTime: firstClip.source_start_sec,
    isAtTimelineEnd: false,
  };
}
