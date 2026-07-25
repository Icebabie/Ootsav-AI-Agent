# Ootsav AI Marketing Agent - Complete Code Dump

**Last Updated:** 2026-07-25  
**Project Location:** `c:\major projects for CV\ootsav-ads`  
**Status:** Production-ready (image generation) | Beta (video generation)

---

## Table of Contents

1. [Project Architecture](#project-architecture)
2. [Configuration](#configuration)
3. [Core Data Models](#core-data-models)
4. [State Management](#state-management)
5. [System Prompts](#system-prompts)
6. [Utilities](#utilities)
7. [Nodes](#nodes)
8. [Graphs](#graphs)
9. [Application Entry Point](#application-entry-point)
10. [Testing & Verification](#testing--verification)
11. [Setup & Dependencies](#setup--dependencies)

---

## Project Architecture

### Overview

Ootsav AI Marketing Agent is a multi-node LangGraph-based conversational AI system that guides users through creating marketing creatives (static images and video reels) for Instagram.

**Core Technologies:**

- **LangChain 1.3.13+**: Conversational AI framework
- **LangGraph 1.2.9**: Graph-based workflow orchestration
- **Google Gemini 3.1 Flash Lite**: LLM for intent extraction and prompt generation
- **MCP (Model Context Protocol) 1.27.0+**: OAuth 2.1 PKCE authentication
- **Higgsfield MCP Server**: Image/video generation with 88+ tools
- **httpx 0.27.0+**: Async HTTP client
- **python-dotenv 1.2.2**: Environment variable management

### Conversation Flow

```
User Input
    ↓
brain node (conversation_graph)
    ↓
Stage Machine:
  ├─ Stage 1: collecting_required_fields
  │   └─ Extract: campaign, content_type, language_style, design_preference
  ├─ Stage 2: collecting_additional_context
  │   └─ Ask for reel-specific fields (if content_type is "reel")
  │   └─ Ask for additional creative context
  ├─ Stage 3: ready_to_generate
  │   └─ Trigger creative_graph
  └─ Stage 4: reviewing_image
      └─ Handle accept/edit/restart actions
```

### Generation Workflow

```
creative_graph (triggered when ready_to_generate)
    ↓
creative_director node
  └─ Transform UserIntent → production prompt
    ↓
[Conditional Routing by content_type]
    ├─ "reel" → video_generator
    └─ else → image_generator
        ↓
    [Call Higgsfield MCP]
      ├─ generate_image or generate_video
      ├─ Poll job_status
      └─ Extract video/image URLs
```

---

## Configuration

### File: `config.py`

```python
#config.py

from pathlib import Path
from dotenv import load_dotenv
import os

load_dotenv()

# Gemini API Key
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Higgsfield MCP Configuration
HIGGSFIELD_MCP_URL = os.getenv(
    "HIGGSFIELD_MCP_URL",
    "https://mcp.higgsfield.ai/mcp"
)

# OAuth token storage path (persisted to disk)
HIGGSFIELD_TOKEN_STORE_PATH = Path(
    os.getenv(
        "HIGGSFIELD_TOKEN_STORE_PATH",
        str(Path.home() / ".config" / "ootsav-ads" / "higgsfield_tokens.json"),
    )
)

# Image Generation Defaults
DEFAULT_IMAGE_MODEL = "gpt_image_2"
DEFAULT_IMAGE_RESOLUTION = "1k"   # Options: 1k, 2k, 4k
DEFAULT_IMAGE_QUALITY = "low"     # Options: low, medium, high
REFERENCE_MEDIA_ROLE = "image"

# Image reference media role (confirmed for gpt_image_2)
MAX_IMAGE_REFERENCE_IMAGES = 4

# Video Generation Defaults [NEEDS TO BE ADDED]
# DEFAULT_VIDEO_MODEL = "marketing_studio_video"
# DEFAULT_VIDEO_ASPECT_RATIO = "9:16"
# DEFAULT_REEL_DURATION_SECONDS = 8
# VIDEO_REFERENCE_MEDIA_ROLE = "image"
# MAX_VIDEO_REFERENCE_IMAGES = 1
```

**Status:** Video configuration constants are imported but not yet defined. Need to add to config.py.

---

## Core Data Models

### File: `models.py`

Pydantic models for structured LLM outputs.

```python
from typing import Optional, Literal
from pydantic import BaseModel


class UserIntent(BaseModel):
    """Extracted user requirements from conversation."""
    campaign: Optional[str] = None
    content_type: Optional[str] = None
    language_style: Optional[str] = None
    design_preference: Optional[str] = None
    additional_context: Optional[list[str]] = None

    # Reel-specific fields (only populated when content_type is "reel")
    reel_hook: Optional[str] = None
    voiceover_preference: Optional[str] = None
    video_length_seconds: Optional[int] = None


class ReviewIntent(BaseModel):
    """User's action after viewing generated image/video."""
    action: Literal["accept", "edit", "restart"]
    edit_request: Optional[str] = None
```

---

## State Management

### File: `state.py`

LangGraph state definitions for both main conversation and creative workflows.

```python
from typing import Annotated
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages


class State(TypedDict):
    """Main conversation state."""
    messages: Annotated[list, add_messages]
    user_intent: dict
    conversation_stage: str
    final_prompt: str
    generated_images: list[str]
    generated_videos: list[str]
    reference_images: list[str]


class CreativeState(TypedDict):
    """Creative generation workflow state."""
    user_intent: dict
    final_prompt: str
    generated_images: list[str]
    generated_videos: list[str]
    reference_images: list[str]
    edit_request: str | None
    generation_error: str | None
```

---

## System Prompts

### File: `prompts.py`

Brain system prompts for conversational intent extraction.

**Key Prompts:**

- `BRAIN_SYSTEM_PROMPT`: Guides the conversational agent
- `INTENT_EXTRACTION_PROMPT`: Instructs LLM how to extract UserIntent
- `REVIEW_INTENT_PROMPT`: Instructs LLM to classify user actions (accept/edit/restart)

### File: `creative_director_prompts.py`

Creative direction system prompt for static image generation.

**Key Components:**

- `CREATIVE_DIRECTOR_ROLE`: Professional role definition
- `OOTSAV_BRAND`: Brand guidelines and positioning
- `MARKETING_PRINCIPLES`: Advertisement strategy rules
- `INSTAGRAM_DESIGN_PRINCIPLES`: Visual design guidelines
- `CONTENT_FORMAT_RULES`: Aspect ratio and layout rules
- `TYPOGRAPHY_RULES`: Text styling guidelines
- `IMAGE_GENERATION_RULES`: Prompt generation instructions
- `OUTPUT_RULES`: Final prompt format requirements

### File: `video_creative_director_prompts.py`

**NEW** - Creative direction system prompt for video/reel generation.

**Key Components:**

- `VIDEO_CREATIVE_DIRECTOR_ROLE`: Adapted for short-form video
- `VIRAL_REEL_PRINCIPLES`: Hook, energy, pacing, voiceover guidelines
- `VIDEO_OUTPUT_RULES`: Single continuous shot requirement
- `VIDEO_CREATIVE_DIRECTOR_SYSTEM_PROMPT`: Combined system prompt

---

## Utilities

### File: `utils/higgsfield_mcp_client.py` (418 lines)

MCP OAuth client with token persistence.

**Key Classes:**

**FileTokenStorage**

- Implements TokenStorage protocol
- Persists OAuth tokens to JSON at `~/.config/ootsav-ads/higgsfield_tokens.json`
- Methods: `get_tokens()`, `set_tokens()`, `get_client_info()`, `set_client_info()`

**HiggsfieldMCP**

- Async wrapper for MCP tool calls
- Methods:
  - `call_tool(tool_name, arguments)`: Generic MCP tool call
  - `upload_local_file(path)`: Upload reference image
  - `import_url(url)`: Import image from URL
  - `generate_image(...)`: Call generate_image tool
  - `get_model_info(model_id)`: Lookup model constraints
  - `list_tools()`: List available tools
  - `list_tool_objects()`: List tool metadata

**OAuth Flow:**

1. First run: Browser opens for Higgsfield login
2. OAuth callback caught on localhost:8765
3. Tokens cached to disk via FileTokenStorage
4. Subsequent runs: Automatic token refresh (no browser needed)

### File: `utils/image_generation.py`

Image generation orchestration via Higgsfield MCP.

**Key Functions:**

- `get_aspect_ratio(content_type)`: Map content type to aspect ratio
- `_resolve_reference_media(item)`: Handle "job:\*", URLs, local files
- `_find_job_ids(data)`: Extract job ID from response
- `_poll_job(job_id)`: Poll until completion
- `_find_urls(data)`: Extract image URLs from result
- `generate_image(prompt, content_type, reference_images)`: Sync wrapper

**Workflow:**

1. Resolve reference images → media_ids
2. Call generate_image → get job_id
3. Poll job_status with backoff
4. Extract URLs from final result
5. Return image URLs

### File: `utils/video_generation.py`

**NEW** - Video/reel generation orchestration.

**Similar pattern to image_generation.py:**

- Call generate_video tool
- Poll with longer budget (40 rounds, 6s delay vs 15 rounds, 4s)
- Accepts only 1 reference image (capped from list)
- Extracts video URLs from result
- Configurable duration in seconds

### File: `utils/llm.py`

Google Gemini integration via LangChain.

```python
llm = ChatGoogleGenerativeAI(
    model="gemini-3.1-flash-lite",
    temperature=0.7
)

def invoke_llm(messages): ...         # Raw LLM call
def extract_user_intent(messages): ...# Structured UserIntent output
def extract_review_intent(messages):...# Structured ReviewIntent output
```

### File: `utils/workflow.py`

Field collection logic and conversation stage management.

**Constants:**

- `FIELD_REGISTRY`: Campaign, content_type, language_style, design_preference
- `REEL_FIELD_REGISTRY`: Reel_hook, voiceover_preference, video_length_seconds
- `REQUIRED_FIELDS`: Base + reel fields when content_type is "reel"

**Functions:**

- `get_missing_fields(user_intent)`: List fields still needed
- `get_next_missing_field(user_intent)`: Get next field instruction
- `is_ready_to_generate(user_intent)`: Check if all fields collected
- `get_workflow_instruction(state, user_intent)`: Build brain instructions

### File: `utils/graph_runner.py`

Entry point for creative workflow execution.

```python
def run_creative_workflow(
    user_intent: dict,
    reference_images: list[str] | None = None,
    edit_request: str | None = None,
    final_prompt: str = "",
):
    """Execute creative_graph with initial state."""
```

---

## Nodes

### File: `nodes/brain.py`

Main conversational orchestrator. Manages all conversation logic, intent extraction, stage progression, and generation triggers.

**Key Functions:**

- `extract_intent(messages)`: Use LLM to extract UserIntent
- `classify_review(messages)`: Use LLM to classify post-generation action
- `update_conversation_stage(stage, intent)`: State machine logic
- `handle_collection(messages, intent, stage, ...)`: Normal conversation flow
- `handle_generation(intent, reference_images)`: Trigger creative_graph
- `handle_review(state)`: Process accept/edit/restart
- `brain(state)`: Main node function

**Notable Features:**

- Reel-specific fields only collected when content_type contains "reel"
- Edit workflow chains previously generated images as references (via "job:<jobId>")
- Reference image trimming to model limits (1 for video, 4 for images)
- Automatic stage transitions based on collected fields

### File: `nodes/creative_director.py`

Transforms UserIntent into production-quality generation prompts.

**Key Functions:**

- `build_user_context(user_intent)`: Static image creative brief
- `build_video_user_context(user_intent)`: Reel creative brief
- `creative_director(state)`: Main node, routes by content type

**Routing:**

- If "reel" in content_type → use VIDEO_CREATIVE_DIRECTOR_SYSTEM_PROMPT
- Else → use CREATIVE_DIRECTOR_SYSTEM_PROMPT

**Edit Support:**

- Appends original prompt + edit_request to brief
- Instructs LLM to preserve unchanged elements

### File: `nodes/image_generator.py`

Calls image generation utility and handles errors.

```python
def image_generator(state):
    # Trim reference_images to MAX_IMAGE_REFERENCE_IMAGES
    # Call generate_image()
    # Return {"generated_images": result} or {"generation_error": error}
```

### File: `nodes/video_generator.py`

**NEW** - Calls video generation utility.

```python
def video_generator(state):
    # Trim reference_images to MAX_VIDEO_REFERENCE_IMAGES (1)
    # Call generate_video(duration_seconds from user_intent)
    # Return {"generated_videos": result} or {"generation_error": error}
```

### File: `nodes/publisher.py`

Currently empty placeholder for future publishing functionality.

---

## Graphs

### File: `graphs/conversation_graph.py`

Single-node conversation orchestrator.

```python
builder = StateGraph(State)
builder.add_node("brain", brain)
builder.add_edge(START, "brain")
builder.add_edge("brain", END)
graph = builder.compile()
```

**Flow:** START → brain → END (brain handles all internal state transitions)

### File: `graphs/creative_graph.py`

Three-node creative generation pipeline with conditional routing.

```
START → creative_director
           ↓
    [route_by_content_type]
           ├─ "reel" → video_generator → END
           └─ else  → image_generator  → END
```

**Routing Function:**

```python
def route_by_content_type(state):
    if "reel" in (state["user_intent"].get("content_type") or "").lower():
        return "video_generator"
    return "image_generator"
```

---

## Application Entry Point

### File: `app.py`

Main CLI application with conversational loop.

```python
def main():
    print("Ootsav AI Marketing Agent for IG")

    state = {
        "messages": [],
        "user_intent": {},
        "conversation_stage": "collecting_required_fields",
        "final_prompt": "",
        "generated_images": [],
        "generated_videos": [],
        "reference_images": [],
    }

    while True:
        user_input = input("You: ")
        if user_input.lower() == "exit": break

        state["messages"].append(HumanMessage(content=user_input))
        state = graph.invoke(state)

        ai_message = state["messages"][-1]
        print(f"🤖 Brain:\n{ai_message.content}\n")

        # Display generated content if available
        if state.get("generated_images"):
            print("🖼 Generated Images")
            for i, img in enumerate(state["generated_images"], 1):
                print(f"{i}. {img}")

        # Display current state
        print(f"Stage: {state['conversation_stage']}")
        print(f"Intent: {state['user_intent']}")
```

**Usage:**

```bash
python app.py
```

---

## Testing & Verification

### File: `fact_check_sora.py`

**UPDATED (2026-07-25)** - Video generation verification script.

**Features:**

- Calls generate_video with marketing_studio_video model
- Displays raw response from MCP server
- Displays extracted structured data
- Extracts and displays video URL (if available)
- Confirms Job ID

```python
async def final_verification():
    # Test video generation with specific prompt
    res = await higgsfield_mcp.call_tool("generate_video", {...})

    print("✅ RAW RESPONSE:")
    print(json.dumps(res, indent=2, default=str))

    print("✅ EXTRACTED DATA:")
    print(json.dumps(data, indent=2))

    if video_url := data.get("video_url"):
        print(f"🎥 VIDEO URL: {video_url}")

    if "jobId" in str(data):
        print(f"🔥 JOB ID: {data.get('jobId')}")
```

**Usage:**

```bash
python fact_check_sora.py
```

---

## Setup & Dependencies

### File: `pyproject.toml`

```toml
[project]
name = "ootsav-ads"
version = "0.1.0"
description = "Ootsav AI Marketing Agent for Instagram"
```

### File: `requirements.txt`

```
langchain==1.3.13
langgraph==1.2.9
langchain-google-genai>=0.3.5
langchain-core>=0.3.28
mcp>=1.27.0
httpx>=0.27.0
python-dotenv>=1.2.2
pydantic>=2.0
```

### Installation & Setup

```bash
# 1. Navigate to project
cd "c:\major projects for CV\ootsav-ads"

# 2. Create virtual environment
python -m venv .venv

# 3. Activate (Windows PowerShell)
.\.venv\Scripts\Activate.ps1

# 4. Install dependencies
pip install -r requirements.txt

# 5. Configure terminal encoding (permanent)
Add-Content -Path $PROFILE `
  -Value '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8'

# 6. Create .env file with API keys
# GEMINI_API_KEY=xxx
# HIGGSFIELD_MCP_URL=https://mcp.higgsfield.ai/mcp

# 7. Run application
python app.py

# 8. First run opens browser for Higgsfield OAuth
# Token cached to ~/.config/ootsav-ads/higgsfield_tokens.json
```

---

## Known Issues & TODOs

### Priority: HIGH

**Missing Video Configuration**

- Add to `config.py`:
  ```python
  DEFAULT_VIDEO_MODEL = "marketing_studio_video"
  DEFAULT_VIDEO_ASPECT_RATIO = "9:16"
  DEFAULT_REEL_DURATION_SECONDS = 8
  VIDEO_REFERENCE_MEDIA_ROLE = "image"
  MAX_VIDEO_REFERENCE_IMAGES = 1
  ```

**Video Model Validation**

- Sora 2 NOT available in Higgsfield's catalog
- Verify available models: `python -m utils.higgsfield_mcp_client`
- Test aspect ratios and duration constraints
- Update DEFAULT_VIDEO_MODEL based on results

### Tested & Working

✅ OAuth token persistence (FileTokenStorage)  
✅ MCP tool discovery (88+ tools available)  
✅ Image generation via gpt_image_2  
✅ Conversation flow with stage progression  
✅ Intent extraction and structured output  
✅ Creative director prompt generation  
✅ Terminal UTF-8 encoding (Windows)  
✅ Video generation schema (submit → poll → resolve)  
✅ Edit workflow with reference image chaining  
✅ fact_check_sora.py with raw response + URL extraction

⚠️ Video generation NOT yet tested end-to-end  
⚠️ Sora 2 model NOT confirmed available

---

## File Structure

```
ootsav-ads/
├── app.py
├── config.py
├── models.py
├── state.py
├── prompts.py
├── creative_director_prompts.py
├── video_creative_director_prompts.py
├── fact_check_sora.py (UPDATED)
├── pyproject.toml
├── requirements.txt
├── README.md
├── utils/
│   ├── higgsfield_mcp_client.py
│   ├── image_generation.py
│   ├── video_generation.py (NEW)
│   ├── llm.py
│   ├── workflow.py
│   ├── graph_runner.py
│   └── helpers.py
├── nodes/
│   ├── brain.py
│   ├── creative_director.py
│   ├── image_generator.py
│   ├── video_generator.py (NEW)
│   └── publisher.py
└── graphs/
    ├── conversation_graph.py
    └── creative_graph.py
```

---

**Last Generated:** 2026-07-25  
**Summary:** Complete codebase documentation with recent video generation additions and fact_check_sora.py enhancements.
