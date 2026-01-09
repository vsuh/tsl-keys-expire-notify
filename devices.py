import os
import requests
from dotenv import load_dotenv

load_dotenv()

TAILSCALE_API_TOKEN = os.getenv('TAILSCALE_API_TOKEN')
# Define your tailnet name, or use '-' for the default
TAILNET = os.getenv("TAILNET") 

def get_tailscale_devices():
    """
    Fetches the list of devices from the Tailscale API.
    """
    # Updated URL to include the tailnet
    url = f"https://api.tailscale.com/api/v2/tailnet/{TAILNET}/devices"
    
    headers = {
        'Authorization': f'Bearer {TAILSCALE_API_TOKEN}',
    }
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()  # Raises an exception for 4xx/5xx status codes
        
        devices = response.json().get('devices', [])
        print(f"Successfully connected to Tailscale API. Found {len(devices)} devices.")
        return devices
        
    except requests.exceptions.HTTPError as e:
        print(f"HTTP error occurred: {e}")
        # It's helpful to see the response body for more context on the error
        if response.status_code == 404:
            print("404 Not Found. Please check your TAILNET name and API endpoint.")
    except requests.exceptions.RequestException as e:
        print(f"Tailscale API connection failed: {e}")
    except ValueError as e:
        print(f"Error decoding JSON response: {e}")
    
    return None  # Indicate failure

# Example usage
if __name__ == "__main__":
    devices = get_tailscale_devices()
    for i in devices:
        print(i)