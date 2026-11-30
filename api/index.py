"""ASGI entrypoint for the hosted Vercel deployment."""
from hosted_mail import create_app

app = create_app()
