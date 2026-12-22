from freefall_win.pointer_loan import PointerLoan


class Mouse:
    def __init__(self, at=(500, 400)):
        self.at, self.puts = at, []

    def where(self):
        return self.at

    def put(self, x, y):
        self.at = (x, y)
        self.puts.append((x, y))


def test_after_a_click_the_pointer_is_back_where_the_user_had_it():
    mouse = Mouse()
    loan = PointerLoan(mouse.where, mouse.put)

    loan.take()
    mouse.at = (16, 16)  # the click
    loan.give_back()

    assert mouse.at == (500, 400) and not loan.out


def test_a_hover_keeps_the_pointer_until_it_is_given_back():
    mouse = Mouse()
    loan = PointerLoan(mouse.where, mouse.put)

    loan.take()
    mouse.at = (16, 16)
    loan.leave()
    hovering = mouse.at, loan.out
    loan.take()  # the next line clicks somewhere else
    mouse.at = (80, 80)
    loan.give_back()

    assert hovering == ((16, 16), True) and mouse.at == (500, 400)


def test_a_pointer_the_user_moved_during_a_hover_is_theirs_again():
    mouse = Mouse()
    loan = PointerLoan(mouse.where, mouse.put)

    loan.take()
    mouse.at = (16, 16)
    loan.leave()
    mouse.at = (900, 700)  # the user reached for the mouse
    loan.give_back()

    assert mouse.at == (900, 700) and mouse.puts == []


def test_a_click_after_the_user_moved_the_mouse_returns_it_to_the_new_place():
    mouse = Mouse()
    loan = PointerLoan(mouse.where, mouse.put)

    loan.take()
    mouse.at = (16, 16)
    loan.leave()
    mouse.at = (900, 700)
    loan.take()
    mouse.at = (80, 80)
    loan.give_back()

    assert mouse.at == (900, 700)


def test_holding_a_button_after_a_hover_does_not_forget_that_the_user_moved_the_mouse():
    mouse = Mouse()
    loan = PointerLoan(mouse.where, mouse.put)

    loan.take()
    mouse.at = (16, 16)
    loan.leave()  # the hover
    mouse.at = (900, 700)  # the user moves the mouse
    loan.leave(moved=False)  # "hold mouse": presses where the pointer is
    loan.give_back()

    assert mouse.at == (900, 700) and mouse.puts == []


def test_giving_back_what_was_never_taken_moves_nothing_and_a_locked_screen_is_no_error():
    mouse = Mouse()
    loan = PointerLoan(mouse.where, mouse.put)
    locked = PointerLoan(lambda: None, mouse.put)

    loan.give_back()
    locked.take()
    locked.give_back()

    assert mouse.puts == [] and not locked.out
