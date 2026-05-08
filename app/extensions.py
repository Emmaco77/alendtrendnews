from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_mail import Mail
from flask_caching import Cache
from flask_wtf.csrf import CSRFProtect
from authlib.integrations.flask_client import OAuth

# Initialize extensions without app — we bind them in the factory
db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
mail = Mail()
cache = Cache()
csrf = CSRFProtect()
oauth = OAuth()

# login_manager is configured in app/__init__.py after User model is imported