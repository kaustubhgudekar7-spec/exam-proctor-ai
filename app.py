"""Run with:  python app.py   then open http://127.0.0.1:5000"""
from proctor import create_app

app = create_app()

if __name__ == "__main__":
    # debug/reloader stay off: the reloader would load the models twice.
    app.run(host=app.config["HOST"], port=app.config["PORT"], debug=False, threaded=True)
