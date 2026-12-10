from __future__ import annotations

from pydantic import BaseModel


class MotionRecipeDefinition(BaseModel):
    """Reusable creative motion & composition recipe curated from Apache-2.0 shot patterns."""

    recipe_id: str
    category: str
    title: str
    recommended_for: str
    default_motion_effect: str
    default_motion_intensity: float
    default_transition: str
    supports_hyperframes_html: bool = True
    sfx_hint: str = "whoosh"
    description: str


MOTION_RECIPES: dict[str, MotionRecipeDefinition] = {
    "floating_ui_card": MotionRecipeDefinition(
        recipe_id="floating_ui_card",
        category="ui_motion",
        title="Floating UI Card",
        recommended_for="Product callouts, feature highlights, app metrics over B-roll or speaker",
        default_motion_effect="push_in",
        default_motion_intensity=0.35,
        default_transition="cross_dissolve",
        sfx_hint="pop",
        description="Glassmorphic dark floating card with crisp header, metric badge, and soft spring entrance.",
    ),
    "dashboard_showcase": MotionRecipeDefinition(
        recipe_id="dashboard_showcase",
        category="product_showcase",
        title="2.5D Dashboard Showcase",
        recommended_for="Web app screenshots, SaaS dashboards, analytics reveals",
        default_motion_effect="screenshot_feature_zoom",
        default_motion_intensity=0.45,
        default_transition="zoom_transition",
        sfx_hint="whoosh",
        description="Framed desktop browser chrome with slow 2.5D tilt zoom into the key dashboard feature region.",
    ),
    "browser_window": MotionRecipeDefinition(
        recipe_id="browser_window",
        category="product_showcase",
        title="Animated Browser Frame",
        recommended_for="Website walkthroughs, landing pages, documentation captures",
        default_motion_effect="pan_down",
        default_motion_intensity=0.3,
        default_transition="slide_left",
        sfx_hint="pop",
        description="Clean browser chrome container with URL pill and smooth vertical scroll reveal.",
    ),
    "mobile_mockup": MotionRecipeDefinition(
        recipe_id="mobile_mockup",
        category="product_showcase",
        title="Mobile Device Frame",
        recommended_for="Mobile apps, social previews, vertical demos",
        default_motion_effect="zoom_in",
        default_motion_intensity=0.35,
        default_transition="whip_pan",
        sfx_hint="whoosh",
        description="Bezel phone frame centered over blurred ambient backdrop with subtle slide-in parallax.",
    ),
    "stat_counter": MotionRecipeDefinition(
        recipe_id="stat_counter",
        category="data_graphics",
        title="Animated Stat Counter",
        recommended_for="Key performance figures, proof points, before/after gains",
        default_motion_effect="zoom_punch",
        default_motion_intensity=0.4,
        default_transition="cut",
        sfx_hint="impact",
        description="High-contrast tabular KPI callout with electric-blue accent underline and label tier.",
    ),
    "timeline_diagram": MotionRecipeDefinition(
        recipe_id="timeline_diagram",
        category="data_graphics",
        title="Step Timeline Flow",
        recommended_for="Multi-step process explanations, architecture workflows",
        default_motion_effect="pan_right",
        default_motion_intensity=0.3,
        default_transition="wipe_left",
        sfx_hint="whoosh",
        description="Horizontal or stacked step node reveal synchronized with narration beats.",
    ),
    "news_card": MotionRecipeDefinition(
        recipe_id="news_card",
        category="documentary_broll",
        title="Evidence / News Headline Card",
        recommended_for="Documentary claims, citations, market context",
        default_motion_effect="push_in",
        default_motion_intensity=0.3,
        default_transition="cross_dissolve",
        sfx_hint="pop",
        description="Editorial clipping card with highlighted keyword phrase inside 80% safe margins.",
    ),
    "kinetic_headline": MotionRecipeDefinition(
        recipe_id="kinetic_headline",
        category="typography",
        title="Kinetic Hook Title",
        recommended_for="Opening hooks (0-3s), chapter transitions, closing takeaway",
        default_motion_effect="zoom_punch",
        default_motion_intensity=0.5,
        default_transition="cut",
        sfx_hint="impact",
        description="Oversized display hook headline with crisp backing scrim and staggered word entry.",
    ),
    "speaker_push_in": MotionRecipeDefinition(
        recipe_id="speaker_push_in",
        category="talking_head",
        title="Talking-Head Slow Push-In",
        recommended_for="Emphasizing spoken thesis statements on camera without harsh jump cuts",
        default_motion_effect="push_in",
        default_motion_intensity=0.28,
        default_transition="cut",
        sfx_hint="whoosh",
        description="Subtle progressive crop push-in anchored to subject focus_x/y.",
    ),
    "bg_blur_spotlight": MotionRecipeDefinition(
        recipe_id="bg_blur_spotlight",
        category="talking_head",
        title="Blurred Backdrop Framing",
        recommended_for="Landscape or square clips placed inside 9:16 portrait reels",
        default_motion_effect="static_hold",
        default_motion_intensity=0.2,
        default_transition="cross_dissolve",
        sfx_hint="whoosh",
        description="Fills portrait canvas cleanly with a Gaussian-blurred duplicate background layer behind sharp media.",
    ),
}


def list_motion_recipes() -> list[dict[str, object]]:
    return [r.model_dump() for r in MOTION_RECIPES.values()]
