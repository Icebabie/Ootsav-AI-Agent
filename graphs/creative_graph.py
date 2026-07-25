from langgraph.graph import StateGraph, START, END

from nodes.creative_director import creative_director
from nodes.image_generator import image_generator
from nodes.video_generator import video_generator

from state import CreativeState


def route_by_content_type(state):
    content_type = (state["user_intent"].get("content_type") or "").lower()

    if "reel" in content_type:
        return "video_generator"

    return "image_generator"


builder = StateGraph(CreativeState)

builder.add_node("creative_director", creative_director)
builder.add_node("image_generator", image_generator)
builder.add_node("video_generator", video_generator)

builder.add_edge(START, "creative_director")

builder.add_conditional_edges(
    "creative_director",
    route_by_content_type,
    {
        "image_generator": "image_generator",
        "video_generator": "video_generator",
    },
)

builder.add_edge("image_generator", END)
builder.add_edge("video_generator", END)

creative_graph = builder.compile()