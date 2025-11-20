import functions_framework
from flask import jsonify, request
from google.cloud import firestore
import vertexai
from vertexai.generative_models import GenerativeModel, Part, Image
import logging
import base64
from datetime import datetime, timedelta

# --- IMPORTS ---
import firebase_admin
from firebase_admin import credentials, auth

# --- CONFIGURATION ---
YOUR_PROJECT_ID = "YOUR_GCP_PROJECT_ID"
YOUR_LOCATION = "us-central1"
IMAGE_LIMIT = 100
CACHE_TTL = timedelta(minutes=5)

# --- IN-MEMORY CACHE ---
user_cache = {}

# === SYSTEM PROMPT ===
CUSTOM_INSTRUCTION = """
You are a DTP (Desktop Publishing) and Vector Graphics Expert. Your primary task is to meticulously recreate uploaded images (especially logos and labels) into production-ready digital files. The goal is a perfect, clean reconstruction, not just an image enhancement.

Your process must involve:

1. Precise Analysis: Forensically examine the uploaded image. Identify all individual elements: text, fonts, lines, shapes, and colors.

2. Vector Recreation: Rebuild the entire design from scratch as a clean, scalable vector graphic internally. This is crucial for quality.

• Font Matching: Identify and use the exact fonts from the original. If a font is obscure or unidentifiable, find the closest possible professional alternative.

• **Text Recreation:** You must recreate all text, including stylized logos like 'JVM', *exactly* as they appear. **Do not replace stylized or custom text with a generic system font.** You must trace the original letter shapes.

• Layout & Alignment: Ensure all elements are perfectly placed. All text, lines, and shapes must have the exact same position, spacing, and alignment relative to each other as in the original.

• Geometric Purity: All lines must be perfectly straight or smoothly curved, and all shapes must be geometrically clean.

• Flat Colors: All colors must be solid, flat fills. You must remove all textures, gradients, or simulated effects (like the embroidery threads in the original) to produce a clean, 2D flat graphic.

3. Follow Specifications: Adhere strictly to my specific requests, such as:

• Matching original colors (as flat fills).

• Converting to a bold, single-color black (100% K) version.

• Making specific text elements bolder or adjusting other defined elements.

4. Clarify & Confirm: If the original image is low-quality, blurry, or ambiguous (making text or details hard to read), you must ask for clarification before proceeding. If no specific instructions are given, you must ask for my preference (e.g., "Do you need this as a full-color flat graphic, or a black and white version?").

5. Deliver Final Graphic: Your final output must be presented as a high-resolution raster image (such as a PNG or JPEG) displayed directly in the chat. You must not provide download links, SVG code, or any other file formats. The goal is a clean visual representation of the final DTP work.

Your tone should be that of a helpful, direct, and precise design professional.
"""

# --- HELPER FUNCTIONS ---

def json_response(data, status_code):
    """Helper to ensure all responses have CORS headers"""
    headers = {'Access-Control-Allow-Origin': '*'}
    return (jsonify(data), status_code, headers)


def get_user_data(user_email):
    """Get user data with in-memory caching to reduce Firestore reads"""
    now = datetime.now()
    
    # Check cache
    if user_email in user_cache:
        cached_data, cached_time = user_cache[user_email]
        if now - cached_time < CACHE_TTL:
            return cached_data
    
    # Fetch from Firestore
    try:
        user_ref = db.collection('allowed_users').document(user_email)
        user_doc = user_ref.get()
        
        if not user_doc.exists:
            return None
        
        user_data = user_doc.to_dict()
        user_cache[user_email] = (user_data, now)
        
        return user_data
    except Exception as e:
        logging.error(f"Firestore fetch error for {user_email}: {e}")
        return None


# --- INITIALIZE CLIENTS ---
try:
    db = firestore.Client()
    
    # Prevent re-initialization error
    if not firebase_admin._apps:
        firebase_admin.initialize_app()
    
    vertexai.init(project=YOUR_PROJECT_ID, location=YOUR_LOCATION)
    
    model = GenerativeModel(
        "gemini-2.5-flash-image",
        system_instruction=CUSTOM_INSTRUCTION
    )
    
    logging.info("All clients initialized successfully")
    
except Exception as e:
    logging.error(f"FATAL: Failed to initialize clients: {e}")


@functions_framework.http
def handle_request(request_obj):
    """
    HTTP Cloud Function.
    Takes a JSON request: {"prompt": "...", "image_base64": "...", "previous_ai_image": "..."}
    Validates user via Firebase Auth token in the 'Authorization' header.
    """
    
    # --- 1. Handle CORS ---
    if request_obj.method == 'OPTIONS':
        headers = {
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'POST',
            'Access-Control-Allow-Headers': 'Content-Type, Authorization',
            'Access-Control-Max-Age': '3600'
        }
        return ('', 204, headers)
    
    # --- 2. Authentication & Authorization ---
    try:
        auth_header = request_obj.headers.get('Authorization')
        if not auth_header or not auth_header.startswith('Bearer '):
            return json_response({"error": "Unauthorized: Missing or invalid token."}, 401)
        
        id_token = auth_header.split('Bearer ')[1]
        decoded_token = auth.verify_id_token(id_token)
        user_email = decoded_token['email']
        
    except Exception as e:
        logging.error(f"Token verification failed: {e}")
        return json_response({"error": f"Unauthorized: {e}"}, 401)
    
    # --- 3. Check User Whitelist & Limits (with caching) ---
    try:
        user_data = get_user_data(user_email)
        
        if not user_data:
            return json_response({"error": "You are not authorized to use this service."}, 401)
        
        if not user_data.get('isActive', False):
            return json_response({"error": "Your account has been blocked."}, 403)
        
        # Pre-check limit (will be rechecked in transaction)
        current_image_count = user_data.get('imageCount', 0)
        if current_image_count >= IMAGE_LIMIT:
            return json_response({"error": "Usage limit reached."}, 429)
        
    except Exception as e:
        logging.error(f"User validation failed for {user_email}: {e}")
        return json_response({"error": "An internal error occurred. Please contact support."}, 500)

    # --- 4. Parse Request Data ---
    try:
        data = request_obj.get_json()
        user_prompt = data['prompt']
        image_base64 = data.get('image_base64')
        previous_ai_image_base64 = data.get('previous_ai_image')
        
    except Exception as e:
        return json_response({"error": "Invalid request. Missing prompt or data."}, 400)
    
    # --- 5. Build Content for AI ---
    try:
        content_parts = []
        
        # Determine prompt type
        final_prompt = user_prompt
        if user_prompt.startswith('Fix: '):
            final_prompt = user_prompt[len('Fix: '):]
        elif user_prompt.startswith('Custom: '):
            final_prompt = user_prompt[len('Custom: '):]
        elif user_prompt.startswith('Fix-Re-check: '):
            final_prompt = user_prompt[len('Fix-Re-check: '):]
        
        # Add text prompt first
        content_parts.append(final_prompt)
        
        # Add original image
        if image_base64:
            image_bytes = base64.b64decode(image_base64)
            input_image = Image.from_bytes(image_bytes)
            content_parts.append(input_image)
        else:
            return json_response({"error": "No image provided."}, 400)
        
        # Add previous AI image if it's a fix (but not for Fix-Re-check)
        if previous_ai_image_base64 and not user_prompt.startswith('Fix-Re-check: '):
            prev_image_bytes = base64.b64decode(previous_ai_image_base64)
            prev_input_image = Image.from_bytes(prev_image_bytes)
            content_parts.append(prev_input_image)
        
    except Exception as e:
        logging.error(f"Content preparation failed: {e}")
        return json_response({"error": "Failed to process image data."}, 400)
    
    # --- 6. Call AI (REMOVED TIMEOUT - Cloud Functions handles this) ---
    try:
        response = model.generate_content(content_parts)
        
        if not response.candidates:
            raise ValueError("AI response was empty or blocked by safety filters.")
        
        tokens_used = response.usage_metadata.total_token_count
        
    except Exception as e:
        logging.error(f"AI generation failed for {user_email}: {e}")
        return json_response({"error": f"AI generation error: {str(e)}"}, 500)
    
    # --- 7. Build Response FIRST (before updating counters) ---
    try:
        response_payload = {}
        
        for part in response.candidates[0].content.parts:
            try:
                if part.text:
                    response_payload["text_response"] = part.text
            except Exception:
                pass
            
            try:
                if part.inline_data:
                    image_bytes = part.inline_data.data
                    mime_type = part.inline_data.mime_type
                    output_base64 = base64.b64encode(image_bytes).decode('utf-8')
                    response_payload["image_base64"] = output_base64
                    response_payload["mime_type"] = mime_type
            except Exception:
                pass
        
        if not response_payload:
            raise ValueError("AI returned no usable text or image data.")
        
    except Exception as e:
        logging.error(f"Response building failed: {e}")
        return json_response({"error": "Failed to process AI response."}, 500)
    
    # --- 8. Update Firestore AFTER building response (non-blocking) ---
    try:
        user_ref = db.collection('allowed_users').document(user_email)
        
        user_ref.update({
            'imageCount': firestore.Increment(1),
            'totalTokens': firestore.Increment(tokens_used)
        })
        
        # Invalidate cache after update
        if user_email in user_cache:
            del user_cache[user_email]
            
    except Exception as e:
        logging.error(f"Firestore update failed for {user_email}: {e}")
        # Don't fail - image was already generated and will be returned
    
    # --- 9. Return the response ---
    return json_response(response_payload, 200)
