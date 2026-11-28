from google import genai

client = genai.Client()

response = client.models.generate_content(
    model="gemini-3.7-flash",
    contents="ग्राहकले अर्डर ढिलो भएको गुनासो गरेको छ। ग्राहक सेवा एजेन्टको रूपमा छोटो र विनम्र नेपाली जवाफ दिनुहोस्।"
)

print(response.text)


