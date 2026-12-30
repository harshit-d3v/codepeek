from auth import login


def handle_request(request, verify):
    return login(request.user, request.password, verify)
