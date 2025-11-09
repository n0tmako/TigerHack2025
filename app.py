# 1. Imports and Setup
from flask import Flask, redirect, request, session, render_template, url_for
from dotenv import load_dotenv
import os
import requests
import json
import base64
from urllib.parse import urlencode, urlunsplit
from google import genai
import random

load_dotenv() # Load environment variables

app = Flask(__name__)
app.secret_key = os.environ.get('APP_SECRET_KEY', 'default_secret')

#ENVIRONMENT VARIABLES (From .env file) ---
# SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, GEMINI_API_KEY, etc.
SPOTIFY_CLIENT_ID = os.environ.get('SPOTIFY_CLIENT_ID')
SPOTIFY_CLIENT_SECRET = os.environ.get('SPOTIFY_CLIENT_SECRET')
SPOTIFY_REDIRECT_URI = os.environ.get('SPOTIFY_REDIRECT_URI')
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_CLIENT = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))


# ----------------------------------------------------
# 2. Auth0/Spotify OAuth Logic (Simplified View)
# NOTE: This is complex and requires setting up Auth0 as a proxy to Spotify. 
# A library like `Authlib` is highly recommended for a full implementation.
@app.route("/login")
def login():
    """Step 1: Redirect user to Spotify for authorization."""
    
    # Define the necessary scope to read the currently playing track
    scope = 'user-read-currently-playing user-read-playback-state user-read-recently-played'
    
    # Generate the Spotify Authorization URL
    auth_url = urlunsplit(('https', 'accounts.spotify.com', '/authorize', urlencode({
        'response_type': 'code',
        'client_id': SPOTIFY_CLIENT_ID,
        'scope': scope,
        'redirect_uri': SPOTIFY_REDIRECT_URI,
        'state': 'SPACE_STATE' # Simple state for this hackathon
    }), ''))
    
    return redirect(auth_url)


@app.route("/callback")
def callback():
    """Step 2: Spotify redirects back here with the authorization code."""
    
    # Check for errors returned by Spotify
    if request.args.get('error'):
        # Handle case where user denies access
        return render_template("index.html", data={'verdict': 'Authentication Failed', 'justification': 'User denied access to the Stellar Array.'})

    code = request.args.get('code')
    if not code:
        # Handle missing code
        return render_template("index.html", data={'verdict': 'Authentication Failed', 'justification': 'Missing authorization code from Spotify.'})

    # Prepare credentials for token exchange
    auth_str = f"{SPOTIFY_CLIENT_ID}:{SPOTIFY_CLIENT_SECRET}"
    base64_auth_header = base64.b64encode(auth_str.encode()).decode()
    
    # Exchange code for token
    token_response = requests.post('https://accounts.spotify.com/api/token', 
        data={
            'grant_type': 'authorization_code',
            'code': code,
            'redirect_uri': SPOTIFY_REDIRECT_URI
        },
        headers={
            'Authorization': f'Basic {base64_auth_header}',
            'Content-Type': 'application/x-www-form-urlencoded'
        }
    )
    
    token_data = token_response.json()

    if 'access_token' in token_data:
        # Store token securely in the session
        session['spotify_token'] = token_data['access_token']
        # Redirect to the main prediction page
        return redirect(url_for('predict_track'))
    else:
        # Handle API error from token exchange
        return render_template("index.html", data={'verdict': 'Token Error', 'justification': f"Could not establish secure session with Spotify. {token_data.get('error_description')}"})


# --- 3. APPLICATION ROUTES ---

@app.route("/")
def home():
    """Default route: Redirects to login if no token, otherwise to prediction."""
    # The 'data' object is passed to Jinja2, which controls what is displayed.
    if 'spotify_token' not in session:
        # Initial view: prompts login
        return render_template("index.html", data={'verdict': 'Please log in to predict your track\'s fate.'})
    
    # If a token exists, try to predict the track
    return redirect(url_for('predict_track'))


@app.route("/predict_track")
def predict_track():
    """Core logic: Fetches Spotify data, calls Gemini, and renders result."""
    token = session.get('spotify_token')
    
    if not token:
        # Should not happen if coming from home, but good guard clause
        return redirect(url_for('login'))

    # --- STEP A: Get Currently Playing Track ---
    headers = {'Authorization': f'Bearer {token}'}
    
    current_track_url = 'https://api.spotify.com/v1/me/player/currently-playing'
    track_response = requests.get(current_track_url, headers=headers)

    if track_response.status_code == 204: # 204 No Content: Nothing playing
        data = {'verdict': 'No Track Playing', 'justification': 'The black hole is waiting... please play some music on Spotify!'}
        return render_template("index.html", data=data)
    
    if track_response.status_code == 401: # 401 Unauthorized: Token expired
        session.pop('spotify_token', None)
        return redirect(url_for('login')) 
        
    try:
        track_data = track_response.json()
        track_id = track_data['item']['id']
        track_name = track_data['item']['name']
        artist_name = track_data['item']['artists'][0]['name']
    except Exception:
        # Handle generic API errors or unexpected JSON structure
        data = {'verdict': 'API ERROR', 'justification': 'Failed to parse track data from the Spotify feed.'}
        return render_template("index.html", data=data)


    # --- STEP B: Get Audio Features (Energy) ---
    features_url = f'https://api.spotify.com/v1/audio-features/{track_id}'
    features_response = requests.get(features_url, headers=headers)

    energy_value = random.uniform(0.3, 0.9)
    energy_disclaimer = "(simulated energy value - Spotify API access restricted)"

    
    # --- STEP C: Call Gemini API ---
    # User query sent to Gemini:
    user_prompt = f"Energy: {energy_value:.2f}, Track: {track_name}, Artist: {artist_name}"
    
    # The System Instruction from the previous chat (Cosmic Safety Auditor) should be pasted here:
    system_instruction_text = (
        "You are the **Cosmic Safety Auditor**, an AI specializing in assessing the gravitational risk of musical energy near celestial hazards, particularly newly discovered black holes. Your purpose is to categorize a musical track as either \"SAFE\" or \"DANGEROUS\" based on its energy value (a float between 0.0 and 1.0). "
        "RULES: 1. If the input Energy value is **0.55 or lower**, the track is **SAFE**. 2. If the input Energy value is **higher than 0.55**, the track is **DANGEROUS**. 3. Your response must be in strict two-line JSON format. 4. The JSON must contain two keys: \"verdict\" and \"justification\". 5. The justification must be a single, unique, scientifically-humorous sentence that links the musical energy level directly to a specific effect on a black hole's gravitational field or accretion disk. Do not include any introductory phrases like \"The reason is...\" or \"Because...\"."
    )

    try:
        gemini_response = GEMINI_CLIENT.models.generate_content(
            model='gemini-2.5-flash',
            contents=user_prompt,
            config=genai.types.GenerateContentConfig(
                system_instruction=system_instruction_text,
                temperature=0.7,
                response_mime_type="application/json",
                response_schema={
                    "type": "OBJECT",
                    "properties": {
                        "verdict": {"type": "STRING", "description": "The final safety verdict: SAFE or DANGEROUS."},
                        "justification": {"type": "STRING", "description": "A single sentence, humorous, space-themed justification."}
                    }
                }
            )
        )
        
        # We expect a JSON response from Gemini
        result_json = json.loads(gemini_response.text)
        verdict = result_json.get('verdict', 'UNKNOWN')
        justification = result_json.get('justification', 'A data vortex prevented analysis.')
        
    except Exception as e:
        verdict = "AI ERROR"
        justification = f"Could not contact Mission Control AI: {e}"

    # --- STEP D: Render Results ---
    data = {
        'verdict': verdict,
        'justification': justification,
        'track': track_name,
        'artist': artist_name,
        'energy': f"{energy_value:.2f}"
    }
    return render_template("index.html", data=data)


# --- 4. RUN THE APP ---
if __name__ == "__main__":
    app.run(debug=True, port=5000)