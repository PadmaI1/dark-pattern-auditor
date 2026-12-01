import base64
from pathlib import Path

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage

load_dotenv()


# STEP 1: Encode the image

image_path = Path("samples/checkout.png")

image_bytes = image_path.read_bytes()

encoded_image = base64.b64encode(
    image_bytes
).decode("utf-8")

image_data_url = (
    f"data:image/png;base64,{encoded_image}"
)


# STEP 2: Initialize the model

llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash",
    temperature=0
)


# STEP 3: Create a multimodal message

message = HumanMessage(
    content=[
        {
            "type": "text",
            "text": (
                "Describe this screenshot. "
                "Extract the visible text and describe "
                "the buttons, checkboxes, prices, "
                "colors and visual hierarchy. "
                "Do not invent information."
            )
        },
        {
            "type": "image_url",
            "image_url": {
                "url": image_data_url
            }
        }
    ]
)


# STEP 4: Send the message

response = llm.invoke([message])


# STEP 5: Display the response

print("\nResponse type:")
print(type(response))

print("\nResponse content:")
print(response.content)

print("\nUsage metadata:")
print(response.usage_metadata)

print("\nResponse metadata:")
print(response.response_metadata)