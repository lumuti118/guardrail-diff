def login(user):
    return user == "alice"

def view(req):
    check_permission(req.user)
    return "secret"
