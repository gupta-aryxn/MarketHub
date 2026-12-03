
import os

import pytest
from dotenv import load_dotenv

load_dotenv()

def test_groq_api():
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        pytest.skip("GROQ_API_KEY not found in environment")

    try:
        from groq import Groq
    except ImportError:
        pytest.skip("groq package not installed in environment")

    try:
        client = Groq(api_key=api_key, base_url="https://api.groq.com")
        response = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=[
                {"role": "user", "content": "Reply exactly: Groq API is working"}
            ],
            max_tokens=50,
        )
        assert response.choices[0].message.content is not None
    except Exception as e:
        pytest.fail(f"Groq API call failed: {e}")

if __name__ == "__main__":
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        print("FAIL: GROQ_API_KEY not found")
        raise SystemExit(1)
    from groq import Groq
    client = Groq(api_key=api_key, base_url="https://api.groq.com")
    response = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[{"role": "user", "content": "Reply exactly: Groq API is working"}],
        max_tokens=50,
    )
    print("SUCCESS: Groq API is working!")
    print("Response:", response.choices[0].message.content)
