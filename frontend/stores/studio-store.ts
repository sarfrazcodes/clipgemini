import { create } from "zustand";
import { ApiError, apiClient } from "@/services/api";
import type { MediaAsset } from "@/types/media";
import type {
  AspectRatioOption,
  CaptionItemSpec,
  CaptionPresetId,
  CaptionWordTiming,
  EditingPlanDocument,
  EditingPlanRead,
  TimelineClipSpec,
} from "@/types/editing-plan";
import type { TranscriptionRead, TranscriptWord } from "@/types/transcription";

export type SelectedTimelineItem =
  | { kind: "clip"; id: string }
  | { kind: "caption"; id: string }
  | null;

export type SaveStatus = "idle" | "saving" | "saved" | "error" | "offline";

const ASPECT_DIMS: Record<AspectRatioOption, [number, number]> = {
  "9:16": [1080, 1920],
  "16:9": [1920, 1080],
  "1:1": [1080, 1080],
};

function makeEmptyPlan(projectId: string): EditingPlanDocument {
  return {
    schema_version: "1.0",
    project_id: projectId,
    user_prompt: "Studio timeline",
    editing_style: "Cinematic",
    plan_summary: "Custom timeline",
    storytelling_approach: "Manual & AI Copilot",
    aspect_ratio: "9:16",
    width: 1080,
    height: 1920,
    target_fps: 30,
    target_duration_seconds: 30,
    estimated_duration_seconds: 0,
    insufficient_footage_notice: null,
    clips: [],
    overlay_clips: [],
    audio_clips: [],
    captions: [],
    subtitles: {
      enabled: true,
      style_id: "classic",
      position: "bottom",
      font_size: 48,
      text_color: "#FFFFFF",
      highlight_color: "#FACC15",
      caption_script: "auto",
    },
    recommendations: {
      pacing: "balanced",
      visual_progression: "chronological",
      storytelling_notes: "",
      opening_strategy: "",
      ending_strategy: "",
    },
    revision_number: 1,
    created_at: new Date().toISOString(),
    generation_status: "completed",
  };
}

function recalculateTimeline(doc: EditingPlanDocument): EditingPlanDocument {
  let t = 0;
  const clips = doc.clips.map((c, idx) => {
    const dur = Math.max(
      0.1,
      Number(((c.source_end_sec - c.source_start_sec) / c.playback_speed).toFixed(3))
    );
    const updated: TimelineClipSpec = {
      ...c,
      sequence_index: idx,
      clip_duration_seconds: dur,
      timeline_start_sec: Number(t.toFixed(3)),
    };
    if (updated.enabled) {
      t = Number((t + dur).toFixed(3));
    }
    return updated;
  });

  return {
    ...doc,
    clips,
    estimated_duration_seconds: Number(t.toFixed(3)),
  };
}

interface StudioState {
  projectId: string;
  planDoc: EditingPlanDocument;
  activePlanId: string | null;
  activeVersion: number | null;
  undoStack: EditingPlanDocument[];
  redoStack: EditingPlanDocument[];
  selectedItem: SelectedTimelineItem;
  clipboardClip: TimelineClipSpec | null;
  playheadSec: number;
  isPlaying: boolean;
  zoomPxPerSec: number;
  saveStatus: SaveStatus;
  saveError: string | null;
  dirty: boolean;
  _saveInFlight: boolean;
  _saveQueued: boolean;
  _mutationSeq: number;

  initFromPlan: (projectId: string, planRead: EditingPlanRead | null) => void;
  applyRemotePlan: (planRead: EditingPlanRead) => void;
  setSelectedItem: (item: SelectedTimelineItem) => void;
  setPlayheadSec: (sec: number) => void;
  setIsPlaying: (playing: boolean) => void;
  setZoomPxPerSec: (px: number) => void;

  mutatePlan: (updater: (prev: EditingPlanDocument) => EditingPlanDocument) => void;
  addAssetToTimeline: (asset: MediaAsset) => void;
  removeBackgroundMusic: () => void;
  reorderClip: (fromIndex: number, toIndex: number) => void;
  trimClip: (clipId: string, sourceStartSec: number, sourceEndSec: number) => void;
  splitClipAtPlayhead: (clipId: string, playheadSec: number) => void;
  duplicateClip: (clipId: string) => void;
  deleteClip: (clipId: string) => void;
  updateClip: (clipId: string, patch: Partial<TimelineClipSpec>) => void;
  copySelectedClip: () => void;
  pasteClipboardClip: () => void;

  generateCaptionsFromTranscripts: (
    transcriptsByAssetId: Record<string, TranscriptionRead>,
    scriptMode?: "auto" | "roman" | "original"
  ) => { generatedCount: number; missingTranscripts: number };
  addCaption: (caption: CaptionItemSpec) => void;
  updateCaption: (captionId: string, patch: Partial<CaptionItemSpec>) => void;
  splitCaption: (captionId: string) => void;
  mergeCaptionWithNext: (captionId: string) => void;
  deleteCaption: (captionId: string) => void;
  setCaptionPresetAll: (styleId: CaptionPresetId) => void;
  setAspectRatio: (ratio: AspectRatioOption) => void;

  undo: () => void;
  redo: () => void;
  commitSave: (summary?: string) => Promise<EditingPlanRead | null>;
}

export const useStudioStore = create<StudioState>((set, get) => ({
  projectId: "",
  planDoc: makeEmptyPlan(""),
  activePlanId: null,
  activeVersion: null,
  undoStack: [],
  redoStack: [],
  selectedItem: null,
  clipboardClip: null,
  playheadSec: 0,
  isPlaying: false,
  zoomPxPerSec: 40,
  saveStatus: "idle",
  saveError: null,
  dirty: false,
  _saveInFlight: false,
  _saveQueued: false,
  _mutationSeq: 0,

  initFromPlan: (projectId, planRead) => {
    const base = planRead?.plan
      ? recalculateTimeline({
          ...makeEmptyPlan(projectId),
          ...planRead.plan,
          clips: (planRead.plan.clips || []).map((c, idx) => ({
            id: c.id || `clip_${idx}_${Date.now()}`,
            sequence_index: idx,
            candidate_id: c.candidate_id || "",
            asset_id: c.asset_id,
            original_filename: c.original_filename || "",
            item_type: c.item_type || "video",
            track_type: c.track_type || "V1",
            source_start_sec: c.source_start_sec,
            source_end_sec: c.source_end_sec,
            clip_duration_seconds: c.clip_duration_seconds,
            timeline_start_sec: c.timeline_start_sec,
            playback_speed: c.playback_speed ?? 1,
            selection_reason: c.selection_reason || "",
            transition_after: "cut",
            volume: c.volume ?? 1,
            muted: c.muted ?? false,
            enabled: c.enabled ?? true,
            fit_mode: c.fit_mode || "cover",
          })),
          captions: planRead.plan.captions || [],
          overlay_clips: planRead.plan.overlay_clips || [],
          audio_clips: planRead.plan.audio_clips || [],
        })
      : makeEmptyPlan(projectId);

    set({
      projectId,
      planDoc: base,
      activePlanId: planRead?.id ?? null,
      activeVersion: planRead?.version ?? null,
      undoStack: [],
      redoStack: [],
      selectedItem: null,
      playheadSec: 0,
      isPlaying: false,
      saveStatus: planRead ? "saved" : "idle",
      saveError: null,
      dirty: false,
    });
  },

  applyRemotePlan: (planRead) => {
    if (!planRead.plan) return;
    const prevDoc = get().planDoc;
    const nextDoc = recalculateTimeline({
      ...makeEmptyPlan(planRead.project_id),
      ...planRead.plan,
    });
    set((state) => ({
      planDoc: nextDoc,
      activePlanId: planRead.id,
      activeVersion: planRead.version,
      undoStack: [...state.undoStack.slice(-29), prevDoc],
      redoStack: [],
      saveStatus: "saved",
      saveError: null,
      dirty: false,
    }));
  },

  setSelectedItem: (item) => set({ selectedItem: item }),
  setPlayheadSec: (sec) =>
    set((state) => ({
      playheadSec: Math.max(
        0,
        Math.min(sec, Math.max(0.1, state.planDoc.estimated_duration_seconds || 60))
      ),
    })),
  setIsPlaying: (playing) => set({ isPlaying: playing }),
  setZoomPxPerSec: (px) => set({ zoomPxPerSec: Math.max(15, Math.min(120, px)) }),

  mutatePlan: (updater) => {
    set((state) => {
      const next = recalculateTimeline(updater(state.planDoc));
      return {
        planDoc: next,
        undoStack: [...state.undoStack.slice(-29), state.planDoc],
        redoStack: [],
        dirty: true,
        saveStatus: "idle",
        _mutationSeq: state._mutationSeq + 1,
      };
    });
  },

  addAssetToTimeline: (asset) => {
    const mediaType =
      asset.media_type ??
      (asset.content_type.startsWith("image/")
        ? "image"
        : asset.content_type.startsWith("audio/")
        ? "audio"
        : "video");
    if (mediaType === "audio") {
      get().mutatePlan((doc) => ({
        ...doc,
        background_music: {
          asset_id: asset.id,
          volume: doc.background_music?.volume ?? 0.35,
          original_audio_volume: doc.background_music?.original_audio_volume ?? 1.0,
          mute_original_audio: doc.background_music?.mute_original_audio ?? false,
          preserve_speech: doc.background_music?.preserve_speech ?? true,
          duck_under_speech: doc.background_music?.duck_under_speech ?? true,
          fade_in_seconds: doc.background_music?.fade_in_seconds ?? 0.5,
          fade_out_seconds: doc.background_music?.fade_out_seconds ?? 1.0,
          start_offset_seconds: 0,
          loop_to_fit: doc.background_music?.loop_to_fit ?? false,
        },
      }));
      return;
    }

    const dur = asset.duration_seconds && asset.duration_seconds > 0 ? asset.duration_seconds : 5.0;
    const newClip: TimelineClipSpec = {
      id: `clip_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      sequence_index: get().planDoc.clips.length,
      candidate_id: "",
      asset_id: asset.id,
      original_filename: asset.original_filename,
      item_type: mediaType,
      track_type: "V1",
      source_start_sec: 0,
      source_end_sec: Number(dur.toFixed(3)),
      clip_duration_seconds: Number(dur.toFixed(3)),
      timeline_start_sec: get().planDoc.estimated_duration_seconds,
      playback_speed: 1,
      selection_reason: "Added manually",
      transition_after: "cut",
      volume: 1,
      muted: false,
      enabled: true,
      fit_mode: "cover",
    };
    get().mutatePlan((doc) => ({ ...doc, clips: [...doc.clips, newClip] }));
    set({ selectedItem: { kind: "clip", id: newClip.id } });
  },

  removeBackgroundMusic: () => {
    get().mutatePlan((doc) => ({
      ...doc,
      background_music: null,
    }));
  },

  reorderClip: (fromIndex, toIndex) => {
    get().mutatePlan((doc) => {
      const next = [...doc.clips];
      if (
        fromIndex < 0 ||
        fromIndex >= next.length ||
        toIndex < 0 ||
        toIndex >= next.length
      )
        return doc;
      const [moved] = next.splice(fromIndex, 1);
      next.splice(toIndex, 0, moved);
      return { ...doc, clips: next };
    });
  },

  trimClip: (clipId, sourceStartSec, sourceEndSec) => {
    if (sourceEndSec <= sourceStartSec + 0.1) return;
    get().mutatePlan((doc) => ({
      ...doc,
      clips: doc.clips.map((c) =>
        c.id === clipId
          ? {
              ...c,
              source_start_sec: Number(Math.max(0, sourceStartSec).toFixed(3)),
              source_end_sec: Number(sourceEndSec.toFixed(3)),
            }
          : c
      ),
    }));
  },

  splitClipAtPlayhead: (clipId, playheadSec) => {
    get().mutatePlan((doc) => {
      const idx = doc.clips.findIndex((c) => c.id === clipId);
      if (idx === -1) return doc;
      const clip = doc.clips[idx];
      const relOut = playheadSec - clip.timeline_start_sec;
      if (relOut <= 0.15 || relOut >= clip.clip_duration_seconds - 0.15) {
        return doc;
      }
      const splitSource = Number(
        (clip.source_start_sec + relOut * clip.playback_speed).toFixed(3)
      );
      const left: TimelineClipSpec = { ...clip, source_end_sec: splitSource };
      const right: TimelineClipSpec = {
        ...clip,
        id: `clip_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        source_start_sec: splitSource,
      };
      const next = [...doc.clips];
      next.splice(idx, 1, left, right);
      return { ...doc, clips: next };
    });
  },

  duplicateClip: (clipId) => {
    get().mutatePlan((doc) => {
      const idx = doc.clips.findIndex((c) => c.id === clipId);
      if (idx === -1) return doc;
      const copy: TimelineClipSpec = {
        ...doc.clips[idx],
        id: `clip_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      };
      const next = [...doc.clips];
      next.splice(idx + 1, 0, copy);
      return { ...doc, clips: next };
    });
  },

  deleteClip: (clipId) => {
    get().mutatePlan((doc) => ({
      ...doc,
      clips: doc.clips.filter((c) => c.id !== clipId),
    }));
    if (get().selectedItem?.id === clipId) {
      set({ selectedItem: null });
    }
  },

  updateClip: (clipId, patch) => {
    get().mutatePlan((doc) => ({
      ...doc,
      clips: doc.clips.map((c) => (c.id === clipId ? { ...c, ...patch } : c)),
    }));
  },

  copySelectedClip: () => {
    const sel = get().selectedItem;
    if (!sel || sel.kind !== "clip") return;
    const clip = get().planDoc.clips.find((c) => c.id === sel.id);
    if (clip) set({ clipboardClip: { ...clip } });
  },

  pasteClipboardClip: () => {
    const cb = get().clipboardClip;
    if (!cb) return;
    const pasted: TimelineClipSpec = {
      ...cb,
      id: `clip_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    };
    get().mutatePlan((doc) => ({ ...doc, clips: [...doc.clips, pasted] }));
    set({ selectedItem: { kind: "clip", id: pasted.id } });
  },

  generateCaptionsFromTranscripts: (transcriptsByAssetId, scriptMode = "auto") => {
    let generatedCount = 0;
    let missingTranscripts = 0;
    get().mutatePlan((doc) => {
      const manual = doc.captions.filter(
        (c) => c.manually_edited && c.text.trim().toLowerCase() !== "new caption"
      );
      const generated: CaptionItemSpec[] = [];
      const styleId = doc.subtitles?.style_id || "classic";
      const pos = doc.subtitles?.position || "bottom";
      const fsize = doc.subtitles?.font_size || 48;

      for (const clip of doc.clips) {
        if (!clip.enabled || clip.item_type !== "video") continue;
        const tr = transcriptsByAssetId[clip.asset_id];
        if (!tr || tr.status !== "completed") {
          missingTranscripts += 1;
          continue;
        }
        const useRoman: boolean =
          scriptMode === "roman" ||
          (scriptMode === "auto" && tr.romanization_status === "completed");
        const words: TranscriptWord[] =
          useRoman && tr.romanized_words?.length ? tr.romanized_words : tr.words;
        if (!words?.length) {
          missingTranscripts += 1;
          continue;
        }

        // Group intersecting words into readable ~3.2s phrases
        const mapped: CaptionWordTiming[] = words
          .filter((w: TranscriptWord) => w.type === "word" && w.start != null && w.end != null)
          .map((w: TranscriptWord): CaptionWordTiming | null => {
            const effS = Math.max(w.start!, clip.source_start_sec);
            const effE = Math.min(w.end!, clip.source_end_sec);
            if (effE <= effS) return null;
            return {
              text: w.text.trim(),
              start: Number(
                (
                  clip.timeline_start_sec +
                  (effS - clip.source_start_sec) / clip.playback_speed
                ).toFixed(3)
              ),
              end: Number(
                (
                  clip.timeline_start_sec +
                  (effE - clip.source_start_sec) / clip.playback_speed
                ).toFixed(3)
              ),
            };
          })
          .filter((w): w is CaptionWordTiming => Boolean(w && w.text));

        let bucket: CaptionWordTiming[] = [];
        const flush = () => {
          if (!bucket.length) return;
          const start = bucket[0].start;
          const end = bucket[bucket.length - 1].end;
          if (end <= start) {
            bucket = [];
            return;
          }
          const overlapsManual = manual.some(
            (m) => !(end <= m.start_time || start >= m.end_time)
          );
          if (!overlapsManual) {
            const txt = bucket.map((b) => b.text).join(" ");
            generated.push({
              caption_id: `cap_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
              text: txt,
              romanized_text: useRoman ? txt : null,
              original_text: useRoman ? null : txt,
              start_time: start,
              end_time: end,
              style_id: styleId,
              position: pos,
              font_size: fsize,
              text_color: "#FFFFFF",
              highlight_color: "#FACC15",
              background_opacity: 0.65,
              outline: true,
              alignment: "center",
              enabled: true,
              manually_edited: false,
              words: bucket,
            });
          }
          bucket = [];
        };

        for (const w of mapped) {
          if (!bucket.length) {
            bucket.push(w);
            continue;
          }
          const txtLen = bucket.map((b) => b.text).join(" ").length + 1 + w.text.length;
          if (txtLen > 56 || w.end - bucket[0].start > 3.5 || w.start - bucket[bucket.length - 1].end > 0.6) {
            flush();
          }
          bucket.push(w);
        }
        flush();
      }

      generatedCount = generated.length;
      if (generatedCount === 0 && manual.length === 0) {
        return doc;
      }
      const merged = [...manual, ...generated].sort((a, b) => a.start_time - b.start_time);
      return {
        ...doc,
        captions: merged,
        subtitles: { ...doc.subtitles, enabled: merged.length > 0, caption_script: scriptMode },
      };
    });
    return { generatedCount, missingTranscripts };
  },

  addCaption: (caption) => {
    get().mutatePlan((doc) => ({
      ...doc,
      captions: [...doc.captions, caption].sort((a, b) => a.start_time - b.start_time),
      subtitles: { ...doc.subtitles, enabled: true },
    }));
  },

  updateCaption: (captionId, patch) => {
    const marksManual =
      patch.text !== undefined ||
      patch.start_time !== undefined ||
      patch.end_time !== undefined;
    get().mutatePlan((doc) => ({
      ...doc,
      captions: doc.captions.map((c) =>
        c.caption_id === captionId
          ? {
              ...c,
              ...patch,
              manually_edited: marksManual ? true : c.manually_edited,
            }
          : c
      ),
    }));
  },

  splitCaption: (captionId) => {
    get().mutatePlan((doc) => {
      const idx = doc.captions.findIndex((c) => c.caption_id === captionId);
      if (idx === -1) return doc;
      const cap = doc.captions[idx];
      const words = cap.text.trim().split(/\s+/);
      if (words.length < 2 || cap.end_time - cap.start_time < 0.4) return doc;
      const midWord = Math.ceil(words.length / 2);
      const midTime = Number(((cap.start_time + cap.end_time) / 2).toFixed(3));
      const left: CaptionItemSpec = {
        ...cap,
        text: words.slice(0, midWord).join(" "),
        end_time: midTime,
        manually_edited: true,
      };
      const right: CaptionItemSpec = {
        ...cap,
        caption_id: `cap_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        text: words.slice(midWord).join(" "),
        start_time: midTime,
        manually_edited: true,
      };
      const next = [...doc.captions];
      next.splice(idx, 1, left, right);
      return { ...doc, captions: next };
    });
  },

  mergeCaptionWithNext: (captionId) => {
    get().mutatePlan((doc) => {
      const ordered = [...doc.captions].sort((a, b) => a.start_time - b.start_time);
      const idx = ordered.findIndex((c) => c.caption_id === captionId);
      if (idx === -1 || idx >= ordered.length - 1) return doc;
      const cur = ordered[idx];
      const nxt = ordered[idx + 1];
      const merged: CaptionItemSpec = {
        ...cur,
        text: `${cur.text} ${nxt.text}`.trim(),
        end_time: Math.max(cur.end_time, nxt.end_time),
        manually_edited: true,
        words: [...(cur.words || []), ...(nxt.words || [])],
      };
      ordered.splice(idx, 2, merged);
      return { ...doc, captions: ordered };
    });
  },

  deleteCaption: (captionId) => {
    get().mutatePlan((doc) => ({
      ...doc,
      captions: doc.captions.filter((c) => c.caption_id !== captionId),
    }));
    if (get().selectedItem?.id === captionId) {
      set({ selectedItem: null });
    }
  },

  setCaptionPresetAll: (styleId) => {
    get().mutatePlan((doc) => ({
      ...doc,
      subtitles: { ...doc.subtitles, enabled: true, style_id: styleId },
      captions: doc.captions.map((c) => ({ ...c, style_id: styleId })),
    }));
  },

  setAspectRatio: (ratio) => {
    const [width, height] = ASPECT_DIMS[ratio];
    get().mutatePlan((doc) => ({
      ...doc,
      aspect_ratio: ratio,
      width,
      height,
    }));
  },

  undo: () => {
    set((state) => {
      if (!state.undoStack.length) return state;
      const previous = state.undoStack[state.undoStack.length - 1];
      return {
        planDoc: previous,
        undoStack: state.undoStack.slice(0, -1),
        redoStack: [...state.redoStack, state.planDoc],
        dirty: true,
        saveStatus: "idle",
      };
    });
  },

  redo: () => {
    set((state) => {
      if (!state.redoStack.length) return state;
      const next = state.redoStack[state.redoStack.length - 1];
      return {
        planDoc: next,
        undoStack: [...state.undoStack, state.planDoc],
        redoStack: state.redoStack.slice(0, -1),
        dirty: true,
        saveStatus: "idle",
      };
    });
  },

  commitSave: async (summary) => {
    const state = get();
    if (!state.projectId) return null;
    if (state._saveInFlight) {
      set({ _saveQueued: true });
      return null;
    }

    const seqAtStart = state._mutationSeq;
    const docSnapshot = state.planDoc;
    const baseVer = state.activeVersion;

    set({ _saveInFlight: true, _saveQueued: false, saveStatus: "saving", saveError: null });
    try {
      const saved = await apiClient.saveEditingPlan(
        state.projectId,
        docSnapshot,
        baseVer,
        summary
      );
      const latestState = get();
      const editedDuringFlight = latestState._mutationSeq !== seqAtStart;

      set({
        activePlanId: saved.id,
        activeVersion: saved.version,
        saveStatus: editedDuringFlight ? "idle" : "saved",
        saveError: null,
        dirty: editedDuringFlight,
        _saveInFlight: false,
      });

      if (editedDuringFlight || latestState._saveQueued) {
        set({ _saveQueued: false });
        void get().commitSave("Queued autosave");
      }
      return saved;
    } catch (err) {
      const isOffline = err instanceof ApiError && err.status === 0;
      const msg = err instanceof Error ? err.message : "Failed to save timeline.";
      set({
        saveStatus: isOffline ? "offline" : "error",
        saveError: msg,
        _saveInFlight: false,
        _saveQueued: false,
      });
      return null;
    }
  },
}));
