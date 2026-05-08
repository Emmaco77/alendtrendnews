# NewsHub — Modern News Platform

A full-featured news website built with Flask and PostgreSQL.

## Features

- 📝 Full CMS with article editor, revisions, and publishing workflow
- 📰 Public-facing news site with categories, search, and live blogs
- 👥 User authentication with roles (admin, editor, author, reader)
- 🔍 Full-text search using PostgreSQL tsvector
- 📸 Media library with drag-and-drop uploads
- ⚡ Real-time live blog updates via Server-Sent Events
- 🎨 Modern responsive UI with Tailwind-like design system
- 📱 Mobile-friendly with dark header, card layouts, and smooth animations
- 🤖 AI integration placeholder for summarization and tagging

## Quick Start

### Prerequisites

- Python 3.10+
- Docker (for PostgreSQL and Redis)

### Setup

```bash
# Clone the repository
git clone <your-repo-url>
cd news-site

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Start PostgreSQL and Redis
docker-compose up -d

# Copy environment file
cp .env.example .env

# Initialize database
flask db init
flask db migrate -m "Initial migration"
flask db upgrade

# Seed categories
flask seed-categories

# Create admin user
flask create-admin

# Run the application
python run.py